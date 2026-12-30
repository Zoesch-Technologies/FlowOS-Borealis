#!/usr/bin/env python3
"""Deterministic native desktop texture; no text, low luminance behind icons."""
from pathlib import Path
import base64, io
import numpy as np
from PIL import Image
root = Path(__file__).resolve().parents[1] / 'assets' / 'borealis'
root.mkdir(exist_ok=True)
y,x = np.mgrid[0:1080,0:1920].astype(np.float32)
x /= 1920; y /= 1080
base = np.zeros((1080,1920,3),np.float32)+[5,12,27]
base += (1-y)[...,None]*[4,7,14]
def band(curve, width, color, strength):
    v = np.exp(-((y-curve)/width)**2)*strength
    return v[...,None]*color
# Silk-like aurora sweeps: brighter to the center/right; dark behind chrome.
curve = .57-.20*np.sin(2*np.pi*(x*.74+.05)) + .035*np.sin(2*np.pi*x*2.1)
base += band(curve,.10,[13,81,77],.8)
base += band(curve-.035,.019,[32,124,102],.60)
base += band(curve+.055,.15,[15,60,92],.72)
curve2=.48+.13*np.sin(2*np.pi*(x*.57+.18))
base += band(curve2,.085,[35,34,86],.80)
base += band(curve2-.046,.015,[44,82,106],.30)
# Soft vignette and darken lower corners, keep UI foreground legible.
base *= (.66+.34*np.exp(-((x-.55)**2+(y-.42)**2)*2.4))[...,None]
img = Image.fromarray(np.clip(base,0,255).astype(np.uint8),'RGB')
buf=io.BytesIO(); img.save(buf,'PNG',optimize=True)
enc=base64.b64encode(buf.getvalue()).decode()
for p in root.glob('wallpaper-*.b64'):p.unlink()
for i,off in enumerate(range(0,len(enc),180000)):
    (root/f'wallpaper-{i:02d}.b64').write_text(enc[off:off+180000]+'\n')
