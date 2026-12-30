#!/usr/bin/env python3
"""Preview exact packed native boot motion maps at 1080p over 3.5s.
Native startup advances phases as hardware stages complete, not on MP4 timing.
The approved, existing boot hum is included in the preview; real HDMI playback
remains hardware-gated. This host-only preview is not a video playback driver.
"""
from pathlib import Path
import struct, subprocess, sys, tempfile
import numpy as np
from PIL import Image
root=Path(__file__).resolve().parents[1]
raw=(root/'build/kernel8.img').read_bytes()
offset=0xA00000-0x80000+24+320000
wallcount=struct.unpack_from('<I',raw,offset+4320)[0]
ptr=offset+4324+4*wallcount
assert raw[ptr:ptr+8] == b'CELS0002'
size,w,h,lx,ly,ls,phases,baseoff,baselen=struct.unpack_from('<9I',raw,ptr+8)
assert (w,h,phases)==(1920,1080,8)
assert ptr+size<=len(raw)
offsets=struct.unpack_from('<9I',raw,ptr+44)
base=raw[ptr+baseoff:ptr+baseoff+baselen]
rows=np.frombuffer(base,dtype='<u4',count=1081)
tokens=np.frombuffer(base,dtype='<u4',offset=4324)
rgb=np.empty((h,w,3),np.uint8)
for y in range(h):
 ts=tokens[rows[y]:rows[y+1]]
 cols=np.stack([(ts>>16)&255,(ts>>8)&255,ts&255],axis=1)
 row=np.repeat(cols,ts>>24,axis=0)
 assert row.shape==(w,3)
 rgb[y]=row.astype(np.uint8)
frame=rgb.copy()
with tempfile.TemporaryDirectory() as tmp:
 t=Path(tmp)
 for phase in range(phases):
  payload=raw[ptr+offsets[phase]:ptr+offsets[phase+1]]
  rows=np.frombuffer(payload,dtype='<u4',count=1081)
  ts=np.frombuffer(payload,dtype='<u4',offset=4324)
  for y in range(h):
   for tok in ts[rows[y]:rows[y+1]]:
    tok=int(tok); x=tok&2047; n=(tok>>11)&2047
    dx=((tok>>22)&31)-16; dy=((tok>>27)&31)-16
    sx=x+dx//2; sy=y+dy//2
    assert 0<=sx<w and 0<=sy<h and sx+n+(dx%2)<=w and sy+(dy%2)<h
    part=rgb[sy,sx:sx+n].astype(np.uint16)
    if dx%2: part=(part+rgb[sy,sx+1:sx+n+1])//2
    if dy%2:
     lower=rgb[sy+1,sx:sx+n].astype(np.uint16)
     if dx%2: lower=(lower+rgb[sy+1,sx+1:sx+n+1])//2
     part=(part+lower)//2
    frame[y,x:x+n]=part
  Image.fromarray(frame).save(t/f'{phase:02}.png')
  # Repeat first and last stage at the end for a continuous visual transition.
 seq=t/'sequence.txt'
 seq.write_text(''.join(f"file '{t/f'{i:02}.png'}'\nduration 0.4375\n" for i in range(8))+f"file '{t/'07.png'}'\n")
 out=Path(sys.argv[1]).resolve()
 subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','concat','-safe','0','-i',str(seq),'-i',str(root/'assets/audio/Astral-Celestial-Hum-3.5s.wav'),'-vf','fps=24,format=yuv420p','-c:v','libx264','-crf','18','-c:a','aac','-b:a','160k','-t','3.5','-movflags','+faststart',str(out)],check=True)
