"""Build independent synthetic BMP/QOI byte and expected pixel vectors."""
from pathlib import Path
import struct
from PIL import Image
import io
P=Path(__file__).resolve().parent
vec=[]
def bmp(w,h,pixels,depth=24,top=False,gap=0,declared=True):
    rows=[pixels[i*w:(i+1)*w] for i in range(h)]
    if not top:rows=rows[::-1]
    dat=b""
    for row in rows:
        r=b"".join(bytes([b,g,r]+([a] if depth==32 else [])) for r,g,b,a in row)
        dat+=r+b"\xa5"*((-len(r))%4)
    size=54+gap+len(dat)
    return struct.pack("<2sIHHI",b"BM",size,0,0,54+gap)+struct.pack("<IiiHHIIiiII",40,w,-h if top else h,1,depth,0,len(dat) if declared else 0,0,0,0,0)+bytes(gap)+dat
def qoi(w,h,chunks,channels=4,cs=0):
    return b"qoif"+struct.pack(">IIBB",w,h,channels,cs)+bytes(chunks)+bytes(7)+b"\1"
def rgba(p):r,g,b,a=p;return a<<24|r<<16|g<<8|b
def good(name,fmt,data,w,h,pixels,cap=262144):
    vec.append((name,fmt,data,len(data),cap,1,w,h,pixels))
def bad(name,fmt,data,status=3,cap=262144,n=None):
    vec.append((name,fmt,data,len(data) if n is None else n,cap,status,0,0,[]))
def mutate(data,offset,blob):return data[:offset]+blob+data[offset+len(blob):]
red=(255,0,0,255);green=(0,255,0,255);blue=(0,0,255,255);white=(255,255,255,255)
# Independent Pillow-produced real BMP byte vector.
im=Image.new("RGB",(3,2)); im.putdata([p[:3] for p in [red,green,blue,white,red,blue]])
buf=io.BytesIO();im.save(buf,format="BMP"); b24=buf.getvalue()
good("BMP_PILLOW_PADDED",1,b24,3,2,[red,green,blue,white,red,blue])
btop=bmp(2,2,[red,green,blue,white],top=True,gap=4,declared=False)
good("BMP_TOPDOWN_GAP",1,btop,2,2,[red,green,blue,white])
b32=bmp(2,1,[(255,0,0,0),(0,0,255,12)],depth=32)
good("BMP_32_IGNORES_RESERVED_X",1,b32,2,1,[red,blue])
good("BMP_SINGLE_PIXEL",1,bmp(1,1,[green]),1,1,[green],cap=4)
bad("BMP_TRUNCATED_HEADER",1,b24[:53]);bad("BMP_TRUNCATED_PIXELS",1,b24[:-1]);bad("BMP_WRONG_MAGIC",1,mutate(b24,0,b"ZZ"))
bad("BMP_SIZE_MISMATCH",1,mutate(b24,2,struct.pack("<I",len(b24)+1)))
bad("BMP_RESERVED",1,mutate(b24,6,b"\x01"))
bad("BMP_DIB_UNSUPPORTED",1,mutate(b24,14,struct.pack("<I",108)),2)
bad("BMP_BAD_OFFSET",1,mutate(b24,10,struct.pack("<I",0xffffffff)))
bad("BMP_OFFSET_BEFORE_HEADER",1,mutate(b24,10,struct.pack("<I",53)))
bad("BMP_ZERO_WIDTH",1,mutate(b24,18,bytes(4)),4)
bad("BMP_NEGATIVE_WIDTH",1,mutate(b24,18,struct.pack("<i",-1)),4)
bad("BMP_MIN_INT_HEIGHT",1,mutate(b24,22,struct.pack("<i",-2147483648)),4)
bad("BMP_HEIGHT_LIMIT",1,mutate(b24,22,struct.pack("<i",257)),4)
bad("BMP_ZERO_HEIGHT",1,mutate(b24,22,bytes(4)),4)
bad("BMP_PLANES",1,mutate(b24,26,b"\x02\0"))
bad("BMP_PALETTE_DEPTH",1,mutate(b24,28,b"\x08\0"),2)
bad("BMP_COMPRESSION",1,mutate(b24,30,struct.pack("<I",1)),2)
bad("BMP_DECLARED_DATA_SIZE",1,mutate(b24,34,struct.pack("<I",1)))
bad("BMP_PALETTE_PRESENT",1,mutate(b24,46,struct.pack("<I",1)),2)
bad("BMP_TOO_SMALL_OUTPUT",1,b24,4,cap=20)
bad("BMP_TRAILING_DATA",1,mutate(b24+b"\0",2,struct.pack("<I",len(b24)+1)))
# Every QOI opcode, reference expected colors calculated independently.
px1=(10,20,30,255);px2=(11,18,30,255);px3=(19,23,32,255);px4=(70,80,90,123)
slot=sum(x*y for x,y in zip(px1,(3,5,7,11)))%64
allop=qoi(8,1,[254,10,20,30,0x72,0xa5,0xb5,255,70,80,90,123,0xc1,slot,0xc0])
good("QOI_ALL_OPS",2,allop,8,1,[px1,px2,px3,px4,px4,px4,px1,px1])
# First opcode run repeats initial opaque black. DIFF wraps below and above.
good("QOI_INITIAL_RUN",2,qoi(3,1,[0xc2]),3,1,[(0,0,0,255)]*3)
good("QOI_WRAP_DIFF",2,qoi(2,1,[0x40,0x7f]),2,1,[(254,254,254,255),(255,255,255,255)])
good("QOI_TRANSPARENT_INDEX",2,qoi(1,1,[0]),1,1,[(0,0,0,0)])
good("QOI_RGB_PRESERVE_ALPHA",2,qoi(2,1,[255,1,2,3,9,254,100,110,120]),2,1,[(1,2,3,9),(100,110,120,9)])
good("QOI_HEADER_RGB_LINEAR",2,qoi(1,1,[254,20,40,60],3,1),1,1,[(20,40,60,255)])
good("QOI_MAX_RUN",2,qoi(62,1,[0xfd]),62,1,[(0,0,0,255)]*62)
bad("QOI_TRUNCATED_HEADER",2,allop[:14])
bad("QOI_WRONG_MAGIC",2,mutate(allop,0,b"abcd"))
bad("QOI_ZERO_WIDTH",2,mutate(allop,4,bytes(4)),4)
bad("QOI_WIDTH_LIMIT",2,mutate(allop,4,struct.pack(">I",257)),4)
bad("QOI_HEIGHT_U32_MAX",2,mutate(allop,8,struct.pack(">I",0xffffffff)),4)
bad("QOI_CHANNELS",2,mutate(allop,12,b"\x02"))
bad("QOI_COLORSPACE",2,mutate(allop,13,b"\x02"))
bad("QOI_BAD_MARKER",2,allop[:-1]+b"\0")
bad("QOI_END_MARKER_GARBAGE",2,mutate(allop,len(allop)-5,b"\x01"))
bad("QOI_RGB_SHORT",2,qoi(1,1,[254,1,2]))
bad("QOI_RGBA_SHORT",2,qoi(1,1,[255,1,2,3]))
bad("QOI_LUMA_SHORT",2,qoi(1,1,[0xa0]))
bad("QOI_RUN_OVERRUN",2,qoi(1,1,[0xc1]))
bad("QOI_EXTRA_CHUNK",2,qoi(1,1,[0xc0,0xc0]))
bad("QOI_UNDERFLOW",2,qoi(2,1,[0xc0]))
bad("QOI_SMALL_DST",2,allop,4,cap=31)
bad("INPUT_LIMIT",1,b24,4,n=65537)
bad("OUTPUT_LIMIT",1,b24,4,cap=262145)
bad("UNKNOWN_FORMAT",99,b24,2)
# Generate native test program with explicit byte stores.
src=['''Define pi fb present offset with rawbuf as whole number and ypos as whole number returning whole number
    Return 0
End definition
Define media check with label as text and actual as whole number and expected as whole number
    If actual is expected
        Run uart puts with "PASS "
    Otherwise
        Run uart puts with "FAIL "
    End if
    Run uart putln with label
End definition
Define kernel main
    Run pi uart0 init
    Set src to 33558528
    Set dst to 34607104
    Set table to 35000000
    Set meta to 35001000
    Set ctx to 35002000
    Set screenbuf to 35003000
''']
for name,fmt,data,n,cap,status,w,h,pixels in vec:
    # each fixture source fully loaded; guards immediately outside declared output capacity
    src.append(f'    # {name}')
    for i,x in enumerate(data):
        src.append(f'    Run mem write u8 with (src plus {i}), {x}')
    src.append('    Run mem write u32 with (dst minus 4), 3735928559')
    src.append(f'    Run mem write u8 with (dst plus {min(cap,262144)}), 165')
    src.append('    Run mem write u32 with (table minus 4), 3735928559')
    src.append('    Run mem write u32 with (table plus 256), 3735928559')
    src.append('    Run mem write u64 with meta, 123')
    src.append('    Run mem write u64 with (meta plus 8), 123')
    src.append('    Run mem write u64 with (meta plus 16), 123')
    src.append(f'    Set rc to result of media decode with (src,{n},dst,{cap},table,meta,{fmt})')
    src.append('    Set ok to 1')
    wantfmt=fmt if status==1 else 0
    src.append(f'    If rc is not {status} or result of mem read u64 with (meta) is not {w} or result of mem read u64 with (meta plus 8) is not {h} or result of mem read u64 with (meta plus 16) is not {wantfmt}')
    src.append('        Set ok to 0\n    End if')
    for i,p in enumerate(pixels):
        src.append(f'    If result of mem read u32 with (dst plus {4*i}) is not {rgba(p)}\n        Set ok to 0\n    End if')
    src.append(f'    If result of mem read u32 with (dst minus 4) is not 3735928559 or result of mem read u8 with (dst plus {min(cap,262144)}) is not 165 or result of mem read u32 with (table minus 4) is not 3735928559 or result of mem read u32 with (table plus 256) is not 3735928559\n        Set ok to 0\n    End if')
    src.append(f'    Run media check with "{name}", ok, 1')
# test exact max 256x256, 1057 *62 +2 pixels. All run op chunks.
runs=65536//62; extra=65536%62
head=b"qoif"+struct.pack(">IIBB",256,256,4,0)
for i,x in enumerate(head):src.append(f'    Run mem write u8 with (src plus {i}), {x}')
src.append(f'''    Set i to 0
    While i is below {runs}
        Run mem write u8 with (src plus 14 plus i), 253
        Increase i by 1
    End while
    Run mem write u8 with (src plus 14 plus {runs}), {191+extra}
    Set i to 0
    While i is below 7
        Run mem write u8 with (src plus 15 plus {runs} plus i), 0
        Increase i by 1
    End while
    Run mem write u8 with (src plus 22 plus {runs}), 1
    Set rc to result of media decode with (src,{23+runs},dst,262144,table,meta,2)
    Set ok to 1
    If rc is not 1 or result of mem read u64 with (meta) is not 256 or result of mem read u64 with (meta plus 8) is not 256
        Set ok to 0
    End if
    Set i to 0
    While i is below 65536
        If result of mem read u32 with (dst plus i multiplied by 4) is not 4278190080
            Set ok to 0
        End if
        Increase i by 1
    End while
    If result of mem read u8 with (dst plus 262144) is not 165
        Set ok to 0
    End if
    Run media check with "QOI_MAX_256x256_ALL_PIXELS", ok, 1
''')
# direct render verification in small 4x4 framebuffer, both byte orders and clip.
r=(200*128+18*127+127)//255;g=(100*128+24*127+127)//255;b=(50*128+38*127+127)//255
src.append(f'''    Run mem write u64 with meta, 2
    Run mem write u64 with (meta plus 8), 1
    Run mem write u64 with (meta plus 16), 2
    Run mem write u32 with dst, {rgba((200,100,50,128))}
    Run mem write u32 with (dst plus 4), {rgba((1,2,3,0))}
    Run mem write u64 with ctx, screenbuf
    Run mem write u64 with (ctx plus 16), 4
    Run mem write u64 with (ctx plus 24), 4
    Run mem write u64 with (ctx plus 32), 16
    Run mem write u64 with (ctx plus 56), 0
    Run mem write u32 with (screenbuf plus 16), 3735928559
    Run media draw bitmap with ctx,dst,meta,1,1
    Run media check with "RENDER_BGR_ALPHA", (result of mem read u32 with (screenbuf plus 20)), {rgba((r,g,b,255))}
    Run media check with "RENDER_FULL_TRANSPARENT", (result of mem read u32 with (screenbuf plus 24)), {rgba((18,24,38,255))}
    Run media check with "RENDER_OUTSIDE_REGION_UNCHANGED", (result of mem read u32 with (screenbuf plus 16)), 3735928559
    Run mem write u64 with (ctx plus 56), 1
    Run media draw bitmap with ctx,dst,meta,1,1
    Run media check with "RENDER_RGB_ALPHA", (result of mem read u32 with (screenbuf plus 20)), {rgba((b,g,r,255))}
    Run mem write u32 with (screenbuf minus 4), 3735928559
    Run media draw bitmap with ctx,dst,meta,-1,0
    Run media check with "RENDER_NEGATIVE_X_CLIP", (result of mem read u32 with (screenbuf minus 4)), 3735928559
    Run media check with "RENDER_CLIPPED_PIXEL", (result of mem read u32 with (screenbuf)), {rgba((38,24,18,255))}
    Run mem write u32 with (screenbuf plus 64), 3735928559
    Run media draw bitmap with ctx,dst,meta,3,3
    Run media check with "RENDER_RIGHT_BOTTOM_GUARD", (result of mem read u32 with (screenbuf plus 64)), 3735928559
    Run uart putln with "MEDIA_VECTOR_DONE"
End definition
''')
(P/"media_vectors.flow").write_text("\n".join(src))
(P/"expected-count.txt").write_text(str(len(vec)+8)+"\n")
print("vectors",len(vec)+8)
