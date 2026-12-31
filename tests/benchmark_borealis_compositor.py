#!/usr/bin/env python3
"""Three alternating runs of identical native drag workload under deterministic QEMU icount.
Inputs: original Key2 and candidate standalone WM harness kernels, both with the same PERF_DRAG_12_US test.
Output is simulated instruction-proportional time, NOT Raspberry Pi wall-clock performance.
"""
import argparse, subprocess, re, statistics, time, selectors, os
from pathlib import Path
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("baseline",type=Path)
ap.add_argument("candidate",type=Path)
args=ap.parse_args()
q=os.environ.get("QEMU_PI4","qemu-system-aarch64")
paths={"source":args.baseline,"candidate":args.candidate}
res={'source':[],'candidate':[]}
for i in range(3):
 for v in (('source','candidate') if i%2==0 else ('candidate','source')):
  path=paths[v]
  p=subprocess.Popen([str(q),'-M','raspi4b','-icount','shift=0,align=off,sleep=off','-kernel',str(path),'-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
  buf=b''; st=time.monotonic()
  try:
   with selectors.DefaultSelector() as s:
    s.register(p.stdout,selectors.EVENT_READ)
    while b'BOREALIS_WM_DONE' not in buf and time.monotonic()-st<30:
     for k,_ in s.select(.2):buf+=os.read(k.fileobj.fileno(),65536)
     if p.poll() is not None:break
   assert b'BOREALIS_WM_DONE' in buf and b'FAIL ' not in buf,buf[-1000:]
   t=int(re.search(rb'PERF_DRAG_12_US=(\d+)',buf)[1])
   res[v].append(t);print(v,i+1,t,'us total for 12 drags',flush=True)
  finally:
   p.terminate();p.wait(timeout=5)
a,b=(statistics.median(res[v]) for v in ('source','candidate'))
print('median baseline',a,'candidate',b,'speedup',a/b,'reduction',1-b/a)
