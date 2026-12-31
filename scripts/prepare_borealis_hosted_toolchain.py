#!/usr/bin/env python3
"""Reconstruct the previously qualified public native toolchain, no signing or deploy access.
Run on Linux x86_64/CPython 3.12. Every Debian archive is pinned by URL and
SHA256; binaries are extracted into the runner's temporary directory, never
installed on the host. No production secrets are accepted or read.
"""
from __future__ import annotations
import argparse, concurrent.futures, hashlib, json, os, platform, re, shlex, shutil, subprocess, sys, urllib.request
from pathlib import Path
HERE=Path(__file__).resolve().parent

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def run(*a,**kw):return subprocess.run([str(x) for x in a],check=True,**kw)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',required=True,type=Path)
    ap.add_argument('--cache',type=Path,help='Explicit offline directory of exact .deb archives')
    ap.add_argument('--flow-checkout',type=Path,help='Explicit offline pinned public Flow checkout')
    a=ap.parse_args();root=a.root.resolve();root.mkdir(mode=0o700,parents=True,exist_ok=False)
    if platform.system()!='Linux' or platform.machine()!='x86_64' or sys.version_info[:2]!=(3,12):raise ValueError('Exact locked build requires Linux x86_64 CPython 3.12')
    lock=json.loads((HERE/'borealis-host-toolchain-lock.json').read_text());packages=lock['packages']
    assert len(packages)==102 and len({x['file'] for x in packages})==102
    archives=root/'archives';sysroot=root/'root';bindir=root/'bin';flow=root/'flow';archives.mkdir();sysroot.mkdir();bindir.mkdir()
    def copy(row):
        n=row['file'];url=row['url'];size=row['bytes'];expected=row['sha256']
        assert Path(n).name==n and re.fullmatch(r'[A-Za-z0-9_.+%~:-]+\.deb',n)
        assert url.startswith(('https://snapshot.debian.org/archive/debian/20261221T000000Z/pool/','https://snapshot.debian.org/archive/debian-security/20261221T000000Z/pool/'))
        assert isinstance(size,int) and 0<size<20*1024*1024 and re.fullmatch('[0-9a-f]{64}',expected)
        dst=archives/n
        if a.cache is not None:
            shutil.copyfile(a.cache/n,dst)
        else:
            with urllib.request.urlopen(url,timeout=60) as src,dst.open('wb') as out:
                remaining=size
                while remaining:
                    b=src.read(min(remaining,1024*1024))
                    if not b:break
                    out.write(b);remaining-=len(b)
                if remaining or src.read(1):raise ValueError('Unexpected archive length: '+n)
        if dst.stat().st_size!=size or sha(dst)!=expected:raise ValueError('Archive SHA256 mismatch: '+n)
        return dst
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:verified=list(pool.map(copy,packages))
    for d in verified:run('dpkg-deb','-x',d,sysroot,stdout=subprocess.DEVNULL)
    lib=sysroot/'usr/lib/x86_64-linux-gnu';ld=lib/'ld-linux-x86-64.so.2'
    assert ld.is_file()
    qemu=sysroot/'usr/bin/qemu-system-aarch64'
    wrappers={name:[sysroot/'usr/bin'/name] for name in ['mcopy','mmd','mdir','mformat','mtype','mdel','minfo','mattrib','qemu-img']}
    wrappers.update({name:[sysroot/'usr/sbin'/name] for name in ['fdisk','sfdisk','parted','mkfs.fat','mkfs.vfat','fsck.fat','fsck.vfat','mkfs.exfat','fsck.exfat']})
    wrappers['qemu-system-aarch64']=[qemu,'-L',sysroot/'usr/share/qemu']
    wrappers['qemu-system-aarch64-icount']=[qemu,'-L',sysroot/'usr/share/qemu','-icount','shift=0,align=off,sleep=off']
    for name,cmd in wrappers.items():
        if not Path(cmd[0]).is_file():raise ValueError('Missing extracted tool: '+name)
        p=bindir/name;p.write_text('#!/bin/sh\nexport QEMU_MODULE_DIR='+shlex.quote(str(lib/'qemu'))+'\nexec '+shlex.join([str(ld),'--library-path',str(lib),*[str(t) for t in cmd]])+' "$@"\n');p.chmod(0o755)
    out=subprocess.check_output([str(bindir/'qemu-system-aarch64'),'--version'],text=True)
    if not re.search(r'QEMU emulator version '+re.escape(lock['qemu_version'])+r'\b',out):raise ValueError('QEMU exact version mismatch')
    if 'raspi4b' not in subprocess.check_output([str(bindir/'qemu-system-aarch64'),'-machine','help'],text=True):raise ValueError('raspi4b unavailable')
    source=str(a.flow_checkout.resolve()) if a.flow_checkout else lock['flow_url']
    run('git','clone','--no-checkout',source,flow)
    run('git','-C',flow,'checkout','--detach',lock['flow_commit'])
    assert subprocess.check_output(['git','-C',str(flow),'rev-parse','HEAD'],text=True).strip()==lock['flow_commit']
    seed=flow/'bootstrap/linux-x86_64/flowc_native'
    if sha(seed)!=lock['flow_seed_sha256']:raise ValueError('Flow seed SHA256 mismatch')
    seed.chmod(0o755)
    text=(flow/'scripts/build-and-test.sh').read_text();m=re.search(r'cat > "\$out/hex2bin\.c" <<\'EOF\'\n(.*?)\nEOF',text,re.S)
    assert m
    build=flow/'build';build.mkdir(exist_ok=True);c=build/'hex2bin.c';c.write_text(m.group(1)+'\n')
    if sha(c)!=lock['hex2bin_c_sha256']:raise ValueError('Decoder source mismatch')
    run('cc','-std=c99','-O2','-o',build/'hex2bin',c)
    assert subprocess.check_output([str(build/'hex2bin'),'BEGIN','END'],input=b'BEGIN\n00ff7f80\nEND\n')==bytes([0,255,127,128])
    print('PASS verified',len(verified),'locked public Debian archives; exact Flow seed and decoder; QEMU',lock['qemu_version'],'raspi4b')
    if os.environ.get('GITHUB_ENV'):
        with open(os.environ['GITHUB_ENV'],'a') as f:f.write(f'FLOW_DIR={flow}\nQEMU_PI4={bindir}/qemu-system-aarch64\n')
    if os.environ.get('GITHUB_PATH'):
        with open(os.environ['GITHUB_PATH'],'a') as f:f.write(str(bindir)+'\n')
    print('Toolchain ready:',root)
if __name__=='__main__':main()
