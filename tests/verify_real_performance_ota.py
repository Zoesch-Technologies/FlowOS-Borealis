#!/usr/bin/env python3
"""Test-only: exact Key2 disk, exact candidate bytes, disposable signing key.
Real native installer with RAM-backed USB and simulated trial boot firmware.
Never writes or signs for the live server.
"""
import argparse,hashlib,json,sys,tempfile,struct
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("key2_source",type=Path,help="Checkout of dot/borealis-ota-integrated at 8d8757a41b7cb6e4e1548e992ae563dc4e58958d")
ap.add_argument("key2_disk",type=Path)
ap.add_argument("candidate_kernel",type=Path)
args=ap.parse_args()
bootstrap=args.key2_source.resolve()
assert 'Return 2026123102' in (bootstrap/'kernel/borealis_ota_manifest.flow').read_text()
sys.path.insert(0,str(bootstrap/'tests'))
sys.path.insert(0,str(bootstrap/'scripts'))
from verify_borealis_ota import test_program, parse_result, extract_p1, mread_p1, fsck_p1
from borealis_doc_harness import build,run
from publish_borealis_ota import build_signed_manifest
ROOT=bootstrap
work=ROOT/'build/pi4/real-perf-ota-test';work.mkdir(parents=True,exist_ok=True)
old=args.key2_disk.read_bytes();new=args.candidate_kernel.read_bytes()
assert hashlib.sha256(old).hexdigest()=='a6fc52702053f77428b4a44b073e3965811e6c0bc9f6c2870bf1df12b9ad3e79'
assert len(new)<=15204352
p1start,p1len=struct.unpack_from('<II',old,454)
p2start=struct.unpack_from('<I',old,470)[0]
id_off=0xe6f000
assert new[id_off:id_off+512]==old[(p2start+16)*512:(p2start+17)*512]
print('PASS exact Key2 image lineage preserved by candidate',flush=True)
with tempfile.TemporaryDirectory(dir=work) as td:
 priv=ec.generate_private_key(ec.SECP256R1());kp=Path(td)/'fixture.pem';kp.write_bytes(priv.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
 pub=priv.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
 manifest=json.dumps(build_signed_manifest(new,2026123103,'borealis-full-20261231-perf1','Native compositor optimization (test-only signature)',kp)).encode()
 kernel=build(work,test_program(),usb_model=True,ota_fixture_pubkey=pub,ota_mbox_model=True)
 print('PASS Key2 native OTA test harness compiled with disposable fixture key',flush=True)
 # Only a local RAM-backed copy is written.
 result=run(kernel,work,mode=4,disk=old,first=manifest,second=new,timeout=240)
 assert parse_result(result.log)==(1,0),result.log
 print('PASS exact 15 MB performance kernel accepted and staged',flush=True)
 after=result.disk;end=(p1start+p1len)*512
 assert after[:p1start*512]==old[:p1start*512] and after[end:]==old[end:]
 print('PASS MBR, System, Recovery, and My Files unchanged bit-for-bit',flush=True)
 before=work/'before.fat';afterp=work/'staged.fat'
 extract_p1(old,p1start,p1len,before);extract_p1(after,p1start,p1len,afterp)
 assert mread_p1(afterp,'KERNEL8.IMG')==mread_p1(before,'KERNEL8.IMG')
 assert mread_p1(afterp,'KERN8B.IMG')==new
 assert fsck_p1(afterp)[0]==0
 print('PASS prior kernel intact, new slot exact, FAT32 clean',flush=True)
 result2=run(kernel,work,mode=5,disk=after,option=2026123102,timeout=90)
 p=work/'rollback.fat';extract_p1(result2.disk,p1start,p1len,p)
 assert b'kernel=kernel8.img' in mread_p1(p,'CONFIG.TXT')
 assert result2.disk[end:]==old[end:]
 print('PASS modeled failed trial retains Key2 and preserves data',flush=True)
 result3=run(kernel,work,mode=5,disk=after,option=2026123103,timeout=90)
 p=work/'committed.fat';extract_p1(result3.disk,p1start,p1len,p)
 assert b'kernel=kern8b.img' in mread_p1(p,'CONFIG.TXT')
 assert result3.disk[end:]==old[end:]
 print('PASS modeled healthy trial commits candidate and preserves data',flush=True)
print('PERFORMANCE_OTA_TEST_DONE',flush=True)
