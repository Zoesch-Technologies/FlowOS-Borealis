"""Bucket-scoped R2 S3 publisher; no real credentials in test fixtures."""
from __future__ import annotations
import json, re
from dataclasses import dataclass
from typing import Callable
from botocore.exceptions import ClientError
from cryptography.exceptions import InvalidSignature

@dataclass
class Stored:
    data: bytes
    etag: str

class BucketStore:
    def __init__(self, client, bucket: str):
        self.client=client
        self.bucket=bucket

    def get(self,key: str,limit: int) -> Stored|None:
        try:
            r=self.client.get_object(Bucket=self.bucket,Key=key)
        except ClientError as e:
            code=str(e.response.get("Error",{}).get("Code",""))
            status=e.response.get("ResponseMetadata",{}).get("HTTPStatusCode")
            if code in ("NoSuchKey","404","NotFound") and status==404:
                return None
            raise RuntimeError(f"R2 read refused for {key}: HTTP {status}, code {code}") from None
        body=r["Body"]
        try:
            if r.get("ContentLength",limit+1)>limit:raise ValueError("R2 object exceeds permitted length")
            data=body.read(limit+1)
            if len(data)>limit or len(data)!=r.get("ContentLength"):raise ValueError("Unexpected R2 object length")
        finally:
            body.close()
        etag=r.get("ETag")
        if not isinstance(etag,str) or not re.fullmatch(r'"[0-9a-fA-F]{32}(?:-\d+)?"',etag):
            raise ValueError("Missing or invalid exact R2 object ETag")
        return Stored(data,etag)

    def put(self,key,data,content_type,**condition):
        if set(condition) not in ({"IfMatch"},{"IfNoneMatch"}):raise ValueError("A conditional object write is mandatory")
        try:
            self.client.put_object(Bucket=self.bucket,Key=key,Body=data,ContentType=content_type,
                CacheControl="no-cache" if key=="manifest.json" else "public, max-age=31536000, immutable",
                **condition)
        except ClientError as e:
            code=str(e.response.get("Error",{}).get("Code",""))
            status=e.response.get("ResponseMetadata",{}).get("HTTPStatusCode")
            raise RuntimeError(f"Conditional R2 write refused for {key}: HTTP {status}, code {code}") from None

def create_store(account,bucket,access,secret):
    import boto3
    from botocore.config import Config
    if not re.fullmatch(r"[0-9a-f]{32}",account) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]",bucket):
        raise ValueError("Invalid R2 endpoint identity")
    if not access or not secret:raise ValueError("Bucket-specific R2 access key and secret are required")
    # Explicit credentials and HTTPS endpoint. No ambient AWS role, provider chain,
    # broad account API token, or bucket administration permission.
    c=boto3.client("s3",region_name="auto",endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=access,aws_secret_access_key=secret,
        config=Config(signature_version="s3v4",s3={"addressing_style":"path"},
                      connect_timeout=15,read_timeout=180,retries={"total_max_attempts":1},
                      request_checksum_calculation="when_required",response_checksum_validation="when_required"))
    return BucketStore(c,bucket)

def release_manifest(m:dict) -> dict:
    if not isinstance(m,dict) or m.get("schema")!=1 or m.get("sig_alg")!="ecdsa-p256-sha256":
        raise ValueError("Unknown manifest schema/signature")
    v=m.get("version")
    if type(v) is not int or not 0<v<2**63:raise ValueError("Manifest version invalid")
    if m.get("kernel_path")!=f"/releases/{v}/kernel8.img":raise ValueError("Manifest path invalid")
    n=m.get("kernel_size")
    if type(n) is not int or not 65536<=n<=15204352:raise ValueError("Manifest bytes invalid")
    if not isinstance(m.get("kernel_sha256"),str) or not re.fullmatch(r"[0-9a-f]{64}",m["kernel_sha256"]):
        raise ValueError("Manifest payload digest invalid")
    for name,limit in (("label",120),("notes",240)):
        x=m.get(name)
        if not isinstance(x,str) or "\r" in x or "\n" in x or "\0" in x or len(x.encode())>limit:raise ValueError("Manifest text invalid")
    if not isinstance(m.get("signature"),str) or not re.fullmatch(r"[a-f0-9]{16,160}",m["signature"]):
        raise ValueError("Manifest DER signature invalid")
    return m

def publish(store,manifest:dict,kernel:bytes,verify_signature:Callable[[dict],None],
            verify_public:Callable[[str,bytes],None]) -> None:
    """No writes until all identity/version checks pass. Payload is never overwritten."""
    import hashlib
    m=release_manifest(manifest);verify_signature(m)
    if len(kernel)!=m["kernel_size"] or hashlib.sha256(kernel).hexdigest()!=m["kernel_sha256"]:
        raise ValueError("Kernel bytes do not match signed metadata")
    current=store.get("manifest.json",8192)
    if current is not None:
        old=release_manifest(json.loads(current.data));verify_signature(old)
        if old["version"]>=m["version"]:raise ValueError("Release must increase the existing authenticated version")
    key=m["kernel_path"].lstrip("/")
    existing=store.get(key,len(kernel))
    if existing is None:
        store.put(key,kernel,"application/octet-stream",IfNoneMatch="*")
    elif existing.data!=kernel:
        raise ValueError("Versioned release key is already occupied by different bytes")
    readback=store.get(key,len(kernel))
    if readback is None or readback.data!=kernel:raise ValueError("R2 payload readback differs before manifest update")
    verify_public(m["kernel_path"],kernel)
    data=(json.dumps(m,indent=2)+"\n").encode()
    # Compare-and-swap avoids replacing another publisher's newer manifest.
    if current is None:
        store.put("manifest.json",data,"application/json",IfNoneMatch="*")
    else:
        store.put("manifest.json",data,"application/json",IfMatch=current.etag)
    actual=store.get("manifest.json",8192)
    if actual is None or actual.data!=data:raise ValueError("Manifest readback differs after write")
    verify_public("/manifest.json",data)
