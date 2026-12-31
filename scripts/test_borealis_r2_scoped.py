"""No network or production credentials: real disposable signatures and S3 stubs."""
from __future__ import annotations
import hashlib,io,json,tempfile,unittest
from pathlib import Path
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.exceptions import InvalidSignature
from botocore.response import StreamingBody
from botocore.stub import Stubber
from botocore.exceptions import ClientError
from borealis_r2_scoped import BucketStore,Stored,create_store,publish
from publish_borealis_ota import canonical_manifest_payload,build_signed_manifest

class FakeStore:
    def __init__(self):
        self.objects={};self.writes=[];self.preempt=False
    def get(self,k,limit):
        if k not in self.objects:return None
        v=self.objects[k]
        if len(v.data)>limit:raise ValueError("oversize")
        return v
    def put(self,k,data,ctype,**condition):
        if k=="manifest.json" and self.preempt:
            raise RuntimeError("fixture: concurrent update")
        if condition=={"IfNoneMatch":"*"}:
            if k in self.objects:raise RuntimeError("fixture: object exists")
        elif "IfMatch" in condition:
            if k not in self.objects or condition["IfMatch"]!=self.objects[k].etag:raise RuntimeError("fixture: conflict")
        else:raise AssertionError("missing conditional write")
        self.writes.append((k,condition))
        self.objects[k]=Stored(data,'"'+hashlib.md5(data).hexdigest()+'"')

class Publisher(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.p=Path(self.tmp.name)/"fixture.pem"
        self.p.write_bytes(self.key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        self.data=b"z"*65536;self.s=FakeStore();self.public=[]
        self.m=build_signed_manifest(self.data,3,"fixture","test only",self.p)
    def verify(self,m):
        v=canonical_manifest_payload(m["version"],m["label"],m["notes"],m["kernel_path"],m["kernel_size"],m["kernel_sha256"])
        self.key.public_key().verify(bytes.fromhex(m["signature"]),v,ec.ECDSA(hashes.SHA256()))
    def pub(self,path,data):
        self.public.append(path)
        assert self.s.objects[path.lstrip("/")].data==data
    def old(self,version):
        b=(json.dumps(build_signed_manifest(self.data,version,"fixture","test only",self.p))+"\n").encode()
        self.s.objects["manifest.json"]=Stored(b,'"'+hashlib.md5(b).hexdigest()+'"')
    def test_initial(self):
        publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertEqual([x[0] for x in self.s.writes],["releases/3/kernel8.img","manifest.json"])
        self.assertEqual(self.public,["/releases/3/kernel8.img","/manifest.json"])
        self.assertEqual([x[1] for x in self.s.writes],[{"IfNoneMatch":"*"},{"IfNoneMatch":"*"}])
    def test_cas(self):
        self.old(2);etag=self.s.objects["manifest.json"].etag
        publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertEqual(self.s.writes[-1],("manifest.json",{"IfMatch":etag}))
    def test_equal_or_rollback_rejected(self):
        for v in (3,4):
            self.old(v)
            with self.assertRaises(ValueError):publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertFalse(self.s.writes)
    def test_bad_existing_signature(self):
        self.old(2);m=json.loads(self.s.objects["manifest.json"].data);m["notes"]="forged"
        self.s.objects["manifest.json"]=Stored(json.dumps(m).encode(),'"'+'a'*32+'"')
        with self.assertRaises(InvalidSignature):publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertFalse(self.s.writes)
    def test_bad_candidate_signature(self):
        self.m["notes"]="forged"
        with self.assertRaises(InvalidSignature):publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertFalse(self.s.writes)
    def test_bad_payload(self):
        with self.assertRaises(ValueError):publish(self.s,self.m,b"x"*len(self.data),self.verify,self.pub)
        self.assertFalse(self.s.writes)
    def test_path_escape(self):
        self.m["kernel_path"]="/other"
        with self.assertRaises(ValueError):publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertFalse(self.s.writes)
    def test_payload_conflict(self):
        self.s.objects["releases/3/kernel8.img"]=Stored(b"x"*len(self.data),'"'+'a'*32+'"')
        with self.assertRaises(ValueError):publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertFalse(self.s.writes)
    def test_identical_orphan_payload_is_reused(self):
        self.s.objects["releases/3/kernel8.img"]=Stored(self.data,'"'+hashlib.md5(self.data).hexdigest()+'"')
        publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertEqual([x[0] for x in self.s.writes],["manifest.json"])
    def test_worker_readback_fail(self):
        def broken(path,data):raise RuntimeError("fixture: worker readback mismatch")
        with self.assertRaises(RuntimeError):publish(self.s,self.m,self.data,self.verify,broken)
        self.assertNotIn("manifest.json",self.s.objects)
    def test_concurrent_manifest_change(self):
        self.old(2);self.s.preempt=True
        with self.assertRaises(RuntimeError):publish(self.s,self.m,self.data,self.verify,self.pub)
        self.assertEqual(json.loads(self.s.objects["manifest.json"].data)["version"],2)

class S3Adapter(unittest.TestCase):
    def setUp(self):
        self.store=create_store("0"*32,"test-bucket","fixture","fixture")
        self.stub=Stubber(self.store.client);self.stub.activate();self.addCleanup(self.stub.deactivate)
    def test_exact_get(self):
        self.stub.add_response("get_object",{"Body":StreamingBody(io.BytesIO(b"test"),4),"ContentLength":4,"ETag":'"'+'a'*32+'"'},{"Bucket":"test-bucket","Key":"x"})
        self.assertEqual(self.store.get("x",4).data,b"test");self.stub.assert_no_pending_responses()
    def test_missing_key_only(self):
        self.stub.add_client_error("get_object","NoSuchKey",http_status_code=404,expected_params={"Bucket":"test-bucket","Key":"x"})
        self.assertIsNone(self.store.get("x",4))
    def test_permission_not_absent(self):
        self.stub.add_client_error("get_object","AccessDenied",http_status_code=403,expected_params={"Bucket":"test-bucket","Key":"x"})
        with self.assertRaises(RuntimeError):self.store.get("x",4)
    def test_condition_verbatim(self):
        self.stub.add_response("put_object",{},{"Bucket":"test-bucket","Key":"x","Body":b"test","ContentType":"application/octet-stream","CacheControl":"public, max-age=31536000, immutable","IfNoneMatch":"*"})
        self.store.put("x",b"test","application/octet-stream",IfNoneMatch="*")
        self.stub.assert_no_pending_responses()
    def test_no_unconditional_write(self):
        with self.assertRaises(ValueError):self.store.put("x",b"test","application/octet-stream")
    def test_concurrent_write_failure(self):
        self.stub.add_client_error("put_object","PreconditionFailed",http_status_code=412,expected_params={"Bucket":"test-bucket","Key":"manifest.json","Body":b"test","ContentType":"application/json","CacheControl":"no-cache","IfMatch":'"'+'a'*32+'"'})
        with self.assertRaises(RuntimeError):self.store.put("manifest.json",b"test","application/json",IfMatch='"'+'a'*32+'"')
        self.stub.assert_no_pending_responses()
if __name__=="__main__":unittest.main(verbosity=2)
