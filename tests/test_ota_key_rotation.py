import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import manage_borealis_ota_key as m

class Rotation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.private = Path(self.tmp.name)/'encrypted.pem'
        self.public = Path(self.tmp.name)/'public.pem'
        self.pw = b'disposable-test-passphrase'
        self.source = m.SOURCE.read_text()
        self.old = hashlib.sha256(m.pinned_point(self.source)[1]).hexdigest()
    def tearDown(self): self.tmp.cleanup()
    def test_generate_and_pin(self):
        fp = m.generate(self.private,self.public,self.pw)
        self.assertIn(b'ENCRYPTED PRIVATE KEY',self.private.read_bytes())
        key = m.read_public(self.public)
        self.assertEqual(fp,m.fingerprint(key))
        patched = m.pin(self.source,key,self.old)
        self.assertEqual(m.pinned_point(patched)[1],m.public_point(key))
        self.assertEqual(hashlib.sha256(m.pinned_point(self.source)[1]).hexdigest(), self.old)
    def test_refuse_overwrite(self):
        m.generate(self.private,self.public,self.pw)
        before = self.private.read_bytes()
        with self.assertRaises(ValueError): m.generate(self.private,self.public,self.pw)
        self.assertEqual(before,self.private.read_bytes())
    def test_refuse_repo_private(self):
        with self.assertRaises(ValueError): m.generate(m.ROOT/'not-a-real-key.pem',self.public,self.pw)
    def test_stale_pin(self):
        m.generate(self.private,self.public,self.pw)
        with self.assertRaises(ValueError): m.pin(self.source,m.read_public(self.public),'0'*64)
    def test_unmatched_secret_denied(self):
        m.generate(self.private,self.public,self.pw)
        with patch.object(m,'require_protected_env') as check:
            with self.assertRaises(ValueError): m.install_secret(self.private,self.pw,self.source)
            check.assert_not_called()
    def test_encrypted_manifest_signature(self):
        import publish_borealis_ota as publisher
        m.generate(self.private,self.public,self.pw)
        manifest=publisher.build_signed_manifest(b"x"*65536, 42, "test", "test", self.private, key_password=self.pw)
        self.assertEqual(manifest["kernel_sha256"],hashlib.sha256(b"x"*65536).hexdigest())
        with self.assertRaises(ValueError):
            publisher.build_signed_manifest(b"x"*65536,42,"test","test",self.private,key_password=b"wrong")
    def test_ota_lineage_guard(self):
        import publish_borealis_ota as publisher
        from build_borealis_image import BOREALIS_ID_KERNEL_OFFSET
        expected = bytes.fromhex((m.ROOT/'security/borealis_ota_lineage.hex').read_text())
        candidate = bytes(BOREALIS_ID_KERNEL_OFFSET) + expected
        publisher.require_release_lineage(candidate)
        with self.assertRaises(ValueError):
            publisher.require_release_lineage(candidate[:-1])
        bad = bytearray(candidate)
        bad[BOREALIS_ID_KERNEL_OFFSET + 24] ^= 1
        with self.assertRaises(ValueError):
            publisher.require_release_lineage(bytes(bad))
        with self.assertRaises(ValueError):
            publisher.require_release_lineage(candidate + b"\x00")

    def test_protected_env_required(self):
        with patch.object(m,'gh_json',return_value={'deployment_branch_policy':{}}):
            with self.assertRaises(ValueError): m.require_protected_env()

if __name__=='__main__': unittest.main(verbosity=2)
