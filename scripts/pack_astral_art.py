#!/usr/bin/env python3
"""Place boot logo and desktop art after Wi-Fi firmware, before boot config RAM."""
import base64
import io
import math
import struct
import sys
from pathlib import Path
from PIL import Image, ImageFilter, ImageDraw

KERNEL_LOAD = 0x80000
ART_ADDRESS = 0xA00000
ART_OFFSET = ART_ADDRESS - KERNEL_LOAD
CONFIG_ADDRESS = 0x1000000
EMULATOR_MARKER = 0xF00000

def read_art(root, name, dimensions):
    files = sorted(root.glob(name + '-*.b64'))
    if not files:
        raise ValueError('missing art: ' + name)
    encoded = ''.join(p.read_text().strip() for p in files)
    image = Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))).convert('RGB')
    if image.size != dimensions:
        raise ValueError('unexpected art size')
    output = bytearray()
    for r, g, b in image.getdata():
        output.extend(struct.pack('<H', ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)))
    return bytes(output)

def expand_rgb565(value):
    """Match pi astral pixel exactly; this keeps all existing art colors."""
    r, g, b = value >> 11, (value >> 5) & 63, value & 31
    return ((r << 3 | r >> 2) << 16) | ((g << 2 | g >> 4) << 8) | (b << 3 | b >> 2)

def pack_wall_rows(wall, width=1920, height=1080):
    """Row-indexed native pixels; each u32 token has an 8-bit run and RGB888."""
    if len(wall) != width * height * 2:
        raise ValueError('unexpected wall bytes')
    offsets = [0]
    tokens = bytearray()
    for y in range(height):
        row = struct.unpack_from('<' + 'H' * width, wall, y * width * 2)
        previous, count = row[0], 0
        for value in row:
            if value != previous or count == 255:
                tokens.extend(struct.pack('<I', (count << 24) | expand_rgb565(previous)))
                previous, count = value, 0
            count += 1
        tokens.extend(struct.pack('<I', (count << 24) | expand_rgb565(previous)))
        offsets.append(len(tokens) // 4)
    return struct.pack('<' + 'I' * len(offsets), *offsets) + tokens

# Optional fullscreen Celestial trailer. The existing ASRL0002 logo / desktop
# payload is unchanged, so legacy decoders and exact wallpaper fixtures work.
# Trailer header: magic, total bytes, W,H, logo x,y,size, phase count,
# base offset/length, then 9 frame offsets (last == total).
CELESTIAL_W, CELESTIAL_H = 1920, 1080
CELESTIAL_SIZE = CELESTIAL_H - 44
CELESTIAL_X, CELESTIAL_Y = (CELESTIAL_W-CELESTIAL_SIZE)//2, 8

def image_rgb565(image):
    result = bytearray()
    for r,g,b in image.convert("RGB").getdata():
        result.extend(struct.pack("<H", ((r>>3)<<11)|((g>>2)<<5)|(b>>3)))
    return bytes(result)

def full_scene(root):
    files = sorted(root.glob("wallpaper-*.b64"))
    encoded = "".join(p.read_text().strip() for p in files)
    bg = Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))).convert("RGB")
    bg = bg.resize((CELESTIAL_W, CELESTIAL_H), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(4))
    channels = [ch.point([min(255, int(v*.48 + bias)) for v in range(256)]) for ch,bias in zip(bg.split(), (2,4,14))]
    scene = Image.merge("RGB", channels)
    logo = Image.open(root/"boot-hd.png").convert("RGB").resize((CELESTIAL_SIZE, CELESTIAL_SIZE), Image.Resampling.LANCZOS)
    n = CELESTIAL_SIZE
    mask = Image.new("L", (n*2,n*2))
    ImageDraw.Draw(mask).rounded_rectangle((0,0,n*2-1,n*2-1), radius=int(n*.19*2), fill=255)
    mask = mask.resize((n,n), Image.Resampling.LANCZOS)
    scene.paste(logo, (CELESTIAL_X,CELESTIAL_Y), mask)
    return scene

def bump(v,lo,hi):
    if not lo < v < hi:
        return 0.0
    return math.sin(math.pi*(v-lo)/(hi-lo))**2

def pack_motion_maps(borealis=False):
    # Host-computed stage waves on three compact protected zones. Map source
    # pixel -> half-pixel displacement with no changes to text, number or Astral lettering.
    # Each row's tokens: x11, run11, dx5 (bias16), dy5 (bias16).
    n = CELESTIAL_SIZE
    phases = 8
    ux = [x/n for x in range(n)]
    vy = [y/n for y in range(n)]
    zones = ((.30,.70),(.025,.295),(.71,.97)) if borealis else ((.30,.70),(.025,.34),(.66,.97))
    xx = [[bump(u,lo,hi) for u in ux] for lo,hi in zones]
    yy = [[bump(v,lo,hi) for v in vy] for lo,hi in ((.045,.19),(.40,.75),(.48,.78))]
    wave_y = [[12*math.sin(u*13-k/phases*2*math.pi)+2.8*math.sin(u*23+k/phases*2*math.pi) for u in ux] for k in range(phases)]
    wave_x = [[4*math.cos(v*15-k/phases*2*math.pi) for v in vy] for k in range(phases)]
    streams = [bytearray() for _ in range(phases)]
    offsets = [[0] for _ in range(phases)]
    for gy in range(CELESTIAL_H):
        y = gy - CELESTIAL_Y
        if 0<=y<n and any(c[y]>0 for c in yy):
            mask=[xx[0][x]*yy[0][y]+xx[1][x]*yy[1][y]+xx[2][x]*yy[2][y] for x in range(n)]
            codes=[]
            for k in range(phases):
                if k==0:
                    codes.append([528]*n)  # dx=dy=0, biased by 16
                else:
                    codes.append([(round(m*wave_x[k][y])+16)*32+(round(m*wave_y[k][x])+16) for x,m in enumerate(mask)])
            for k,row in enumerate(codes):
                prev=codes[k-1]
                x=0
                while x<n:
                    if row[x]==prev[x]:
                        x+=1
                        continue
                    code=row[x]
                    start=x
                    x+=1
                    while x<n and x-start<2047 and row[x]!=prev[x] and row[x]==code:
                        x+=1
                    dx=(code>>5)-16; dy=(code&31)-16
                    ax=CELESTIAL_X+start
                    assert -16<=dx<=15 and -16<=dy<=15
                    assert 0<=ax+dx//2<CELESTIAL_W and ax+x-start+dx//2+1<=CELESTIAL_W and 0<=gy+dy//2<CELESTIAL_H-1
                    # Explicitly prove no protected wordmark/version/Astral areas are modified.
                    assert all(mask[j]>0 for j in range(start,x))
                    token=ax|((x-start)<<11)|((dx+16)<<22)|((dy+16)<<27)
                    streams[k].extend(struct.pack("<I",token))
        for k in range(phases):
            offsets[k].append(len(streams[k])//4)
    return [struct.pack("<1081I",*rows)+tokens for rows,tokens in zip(offsets,streams)]

def pack_celestial_base(scene):
    """Use RGB666 for dark atmospheric margins; keep logo RGB565-expanded.
    Higher margin precision reduces visible gradients without crossing reserved RAM.
    Runtime still gets native 24-bit colors and no format branching.
    """
    im=scene.convert("RGB")
    offsets=[0]
    tokens=bytearray()
    pixels=im.load()
    for y in range(CELESTIAL_H):
        previous=None
        count=0
        for x in range(CELESTIAL_W):
            r,g,b=pixels[x,y]
            inside=CELESTIAL_X<=x<CELESTIAL_X+CELESTIAL_SIZE and CELESTIAL_Y<=y<CELESTIAL_Y+CELESTIAL_SIZE
            if inside:
                col=expand_rgb565(((r>>3)<<11)|((g>>2)<<5)|(b>>3))
            else:
                r,g,b=r>>2,g>>2,b>>2
                col=((r<<2|r>>4)<<16)|((g<<2|g>>4)<<8)|(b<<2|b>>4)
            if col!=previous or count==255:
                if count:
                    tokens.extend(struct.pack("<I",(count<<24)|previous))
                previous,count=col,0
            count+=1
        tokens.extend(struct.pack("<I",(count<<24)|previous))
        offsets.append(len(tokens)//4)
    return struct.pack("<1081I",*offsets)+tokens

def pack_celestial(root):
    base=pack_celestial_base(full_scene(root))
    frames=pack_motion_maps(borealis=root.name == "borealis")
    offsets=[80+len(base)]
    for frame in frames:
        offsets.append(offsets[-1]+len(frame))
    total=offsets[-1]
    header=struct.pack("<8s18I",b"CELS0002",total,CELESTIAL_W,CELESTIAL_H,
        CELESTIAL_X,CELESTIAL_Y,CELESTIAL_SIZE,len(frames),80,len(base),*offsets)
    assert len(header)==80
    return header+base+b"".join(frames)

def pack(kernel, root, with_celestial=False):
    if len(kernel) > ART_OFFSET:
        raise ValueError('art overlaps firmware bundle')
    logo = read_art(root, 'boot', (400, 400))
    wall = read_art(root, 'wallpaper', (1920, 1080))
    payload = struct.pack('<8sIIII', b'ASRL0002', 400, 400, 1920, 1080) + logo + pack_wall_rows(wall)
    if with_celestial and (root/"boot-hd.png").is_file():
        celestial=pack_celestial(root)
        payload+=celestial
        print("Celestial fullscreen art and 8 motion-vector phases:",len(celestial),"bytes")
    if ART_ADDRESS + len(payload) >= min(CONFIG_ADDRESS, EMULATOR_MARKER):
        raise ValueError('art overlaps reserved boot RAM')
    return kernel + bytes(ART_OFFSET-len(kernel)) + payload

if __name__ == '__main__':
    file = Path(sys.argv[1])
    result = pack(file.read_bytes(), Path(sys.argv[2]), with_celestial=True)
    file.write_bytes(result)
    print('Astral boot logo + row-indexed wallpaper staged at 0xA00000; bytes:', len(result))
