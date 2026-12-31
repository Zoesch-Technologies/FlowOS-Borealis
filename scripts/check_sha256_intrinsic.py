#!/usr/bin/env python3
"""Prove the checked-in Flow intrinsic bytes are exactly the auditable assembly.
Requires GNU AArch64 binutils; set AARCH64_AS and AARCH64_OBJCOPY if needed.
"""
import os,re,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
s=(root/"compiler/native_arm64.flow").read_text()
start=s.index('Otherwise if s1 is "arm sha256 blocks"')
end=s.index("Otherwise if s1 is",start+1)
body=s[start:end]
hexcode="".join(re.findall(r'Append "([0-9a-f]{8})" to chunks',body))
count=int(re.search(r"Increase code len by (\d+)",body)[1])
expected=bytes.fromhex(hexcode)
assert len(expected)==count
with tempfile.TemporaryDirectory() as td:
 obj=Path(td)/"intrinsic.o";binary=Path(td)/"intrinsic.bin"
 subprocess.run([os.environ.get("AARCH64_AS","aarch64-linux-gnu-as"),"-march=armv8-a",str(root/"compiler/intrinsics/sha256_blocks.S"),"-o",str(obj)],check=True)
 subprocess.run([os.environ.get("AARCH64_OBJCOPY","aarch64-linux-gnu-objcopy"),"--only-section=.text","-O","binary",str(obj),str(binary)],check=True)
 assert binary.read_bytes()==expected,"compiler bytes do not match assembly"
print(f"PASS exact SHA-256 intrinsic assembly match ({count} bytes, ARMv8-A)")
