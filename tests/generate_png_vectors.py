"""Independently generate synthetic PNG/zlib vectors; no decoder runs on host OS."""
import struct,zlib,binascii,io
from pathlib import Path
from PIL import Image
P=Path(__file__).resolve().parent
S=b"\x89PNG\r\n\x1a\n"
def chunk(t,d=b""):return struct.pack(">I",len(d))+t+d+struct.pack(">I",binascii.crc32(t+d)&0xffffffff)
def head(w,h,ct=6,depth=8,comp=0,flt=0,interlace=0):return chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,depth,ct,comp,flt,interlace))
def pack(w,h,z,ct=6,depth=8,interlace=0,splits=None,extra=b""):
    chunks=[z] if splits is None else [z[a:b] for a,b in zip([0]+splits,splits+[len(z)])]
    return S+head(w,h,ct,depth,interlace=interlace)+extra+b"".join(chunk(b"IDAT",x) for x in chunks)+chunk(b"IEND")
def compress(raw,level=6,strategy=zlib.Z_DEFAULT_STRATEGY):
    c=zlib.compressobj(level,zlib.DEFLATED,15,8,strategy);return c.compress(raw)+c.flush()
def pixels_rgba(raw,ct):
    out=[]
    for row in raw:
        bpp={0:1,2:3,4:2,6:4}[ct]
        for i in range(0,len(row),bpp):
            p=row[i:i+bpp]
            if ct==0:r=g=b=p[0];a=255
            elif ct==2:r,g,b=p;a=255
            elif ct==4:r=g=b=p[0];a=p[1]
            else:r,g,b,a=p
            out.append(a<<24|r<<16|g<<8|b)
    return out
def paeth(a,b,c):
    p=a+b-c;d=[abs(p-a),abs(p-b),abs(p-c)]
    return [a,b,c][d.index(min(d))]
def filtered(rows,bpp,filters):
    out=bytearray();prev=bytes(len(rows[0]))
    for row,f in zip(rows,filters):
        out.append(f)
        for i,v in enumerate(row):
            a=row[i-bpp] if i>=bpp else 0;b=prev[i];c=prev[i-bpp] if i>=bpp else 0
            pred=[0,a,b,(a+b)//2,paeth(a,b,c)][f]
            out.append((v-pred)&255)
        prev=row
    return bytes(out)
vec=[]
def good(name,data,w,h,colors,cap=262144,constant=None):
    vec.append((name,data,len(data),cap,1,w,h,colors,constant))
def bad(name,data,status=3,cap=262144,n=None):
    vec.append((name,data,len(data) if n is None else n,cap,status,0,0,[],None))
def bitkind(z):return (z[2]>>1)&3
# 5 filters with mixed nontrivial values and wrap; exact row-major RGBA.
rows=[bytes((x*73+y*91+17)%256 for x in range(12)) for y in range(5)]
raw=filtered(rows,4,[0,1,2,3,4])
stored=compress(raw,0);fixed=compress(raw,6,zlib.Z_FIXED)
assert bitkind(stored)==0 and bitkind(fixed)==1
good("PNG_STORED_ALL_FILTERS_RGBA",pack(3,5,stored),3,5,pixels_rgba(rows,6))
good("PNG_FIXED_ALL_FILTERS_RGBA",pack(3,5,fixed,splits=[1,2,7,len(fixed)-3]),3,5,pixels_rgba(rows,6))
# Dynamic first block chosen by real independent zlib encoder.
w,h=40,30
rowsdyn=[bytes((x//3+y)%6*31 for x in range(w*3)) for y in range(h)]
# Ensure zlib selects true dynamic block and overlapping LZ references.
dyn=compress(filtered(rowsdyn,3,[0]*h),9)
assert bitkind(dyn)==2,(len(dyn),bitkind(dyn))
good("PNG_DYNAMIC_RGB_1200_PIXELS",pack(w,h,dyn,2),w,h,pixels_rgba(rowsdyn,2))
gray=[bytes([0,127,255,25]),bytes([6,72,99,200])]
good("PNG_GRAY",pack(4,2,compress(filtered(gray,1,[4,3])),0),4,2,pixels_rgba(gray,0),32)
ga=[bytes([12,0,255,128]),bytes([199,9,30,255])]
good("PNG_GRAY_ALPHA",pack(2,2,compress(filtered(ga,2,[4,4])),4),2,2,pixels_rgba(ga,4))
# Independent Pillow PNG output.
im=Image.new("RGBA",(3,2)); pix=[(255,0,0,255),(0,255,0,255),(0,0,255,255),(1,2,3,4),(17,18,19,200),(100,90,80,0)];im.putdata(pix)
buf=io.BytesIO();im.save(buf,format="PNG")
good("PNG_PILLOW_RGBA",buf.getvalue(),3,2,[a<<24|r<<16|g<<8|b for r,g,b,a in pix])
good("PNG_ANCILLARY_ALLOWED",pack(3,5,fixed,extra=chunk(b"tEXt",b"Note\0Synthetic")),3,5,pixels_rgba(rows,6))
# Max bitmap cap, constant RGBA fully compared on target.
maxraw=(b"\0"+bytes([17,31,47,127])*256)*256
maxz=compress(maxraw,9)
assert bitkind(maxz)==2
good("PNG_MAX_256x256",pack(256,256,maxz),256,256,[],constant=0x7f111f2f)
# All five filters in first scanline tested independently.
for f in range(5):
    row=[bytes([31,250,1,55,66,77])]
    good(f"PNG_FIRST_ROW_FILTER_{f}",pack(2,1,compress(filtered(row,3,[f])),2),2,1,pixels_rgba(row,2))
# Differential corpus over deterministic pseudo-random pixels and palette-like
# low entropy runs, varying channels, dimensions, filters, zlib levels, strategies
# and IDAT fragmentation. The host computes source pixels, never decodes.
import random
rng=random.Random(20261230)
for j in range(16):
    ct=[0,2,4,6][j%4];bpp={0:1,2:3,4:2,6:4}[ct]
    ww=2+j%7;hh=2+j%6
    rowsj=[bytes(rng.randrange(256) if j%2 else rng.randrange(4)*63 for _ in range(ww*bpp)) for _ in range(hh)]
    rawj=filtered(rowsj,bpp,[rng.randrange(5) for _ in rowsj])
    strategy=[zlib.Z_DEFAULT_STRATEGY,zlib.Z_FIXED,zlib.Z_HUFFMAN_ONLY,zlib.Z_RLE][j%4]
    zj=compress(rawj,[0,1,6,9][j%4],strategy)
    good(f"PNG_DIFF_CORPUS_{j:02}",pack(ww,hh,zj,ct,splits=[2,len(zj)//2]),ww,hh,pixels_rgba(rowsj,ct))
# A true multiblock zlib stream with flush boundaries.
c=zlib.compressobj(6)
multi=c.compress(raw[:19])+c.flush(zlib.Z_SYNC_FLUSH)+c.compress(raw[19:])+c.flush()
good("PNG_MULTI_BLOCK_STREAM",pack(3,5,multi),3,5,pixels_rgba(rows,6))
base=pack(3,5,fixed)
bad("PNG_BAD_SIGNATURE",b"X"+base[1:])
bad("PNG_TRUNCATED",base[:-2])
bad("PNG_BAD_CRC",base[:-1]+bytes([base[-1]^1]))
bad("PNG_MISSING_IEND",base[:-12])
bad("PNG_TRAILING_DATA",base+b"\0")
bad("PNG_IEND_LENGTH",base[:-12]+chunk(b"IEND",b"x"))
bad("PNG_IHDR_NOT_FIRST",S+chunk(b"tEXt",b"k\0v")+base[8:])
bad("PNG_IHDR_DUPLICATE",S+head(3,5)+base[8:])
bad("PNG_IHDR_LENGTH",S+chunk(b"IHDR",bytes(12))+base[33:])
bad("PNG_IDAT_MISSING",S+head(3,5)+chunk(b"IEND"))
bad("PNG_IDAT_NONCONSECUTIVE",S+head(3,5)+chunk(b"IDAT",fixed[:4])+chunk(b"tEXt",b"k\0v")+chunk(b"IDAT",fixed[4:])+chunk(b"IEND"))
bad("PNG_CHUNK_LENGTH_OVERFLOW",S+head(3,5)+b"\xff\xff\xff\xffIDAT"+bytes(10)+chunk(b"IEND"))
bad("PNG_CHUNK_TYPE_INVALID",S+head(3,5)+chunk(b"t1Xt",b"x")+base[33:])
bad("PNG_RESERVED_CHUNK_BIT",S+head(3,5)+chunk(b"texT",b"x")+base[33:])
bad("PNG_UNKNOWN_CRITICAL",pack(3,5,fixed,extra=chunk(b"ABCD",b"x")),2)
bad("PNG_PALETTE",pack(3,5,fixed,ct=3),2)
bad("PNG_TRNS_UNSUPPORTED",pack(3,5,fixed,extra=chunk(b"tRNS",b"xx")),2)
bad("PNG_APNG_UNSUPPORTED",pack(3,5,fixed,extra=chunk(b"acTL",bytes(8))),2)
bad("PNG_DEPTH_16",pack(3,5,fixed,depth=16),2)
bad("PNG_INTERLACE",pack(3,5,fixed,interlace=1),2)
bad("PNG_COMPRESSION_METHOD",S+head(3,5,comp=1)+base[33:],2)
bad("PNG_FILTER_METHOD",S+head(3,5,flt=1)+base[33:],2)
bad("PNG_ZERO_WIDTH",pack(0,5,fixed),4)
bad("PNG_DIMENSION_LIMIT",pack(257,1,fixed),4)
bad("PNG_U32_DIMENSION",pack(0xffffffff,1,fixed),4)
bad("PNG_SMALL_OUTPUT",base,4,cap=59)
bad("PNG_INPUT_LIMIT",base,4,n=65537)
bad("PNG_INVALID_FILTER",pack(1,1,compress(bytes([5,1,2,3,4]))))
bad("PNG_ADLER_MISMATCH",pack(3,5,fixed[:-1]+bytes([fixed[-1]^1])))
bad("PNG_ZLIB_HEADER",pack(3,5,b"\0"+fixed[1:]))
bad("PNG_ZLIB_FDICT",pack(3,5,b"\x78\x20"+fixed[2:]))
bad("PNG_ZLIB_TRAILING_DEFLATE_BYTE",pack(3,5,fixed[:-4]+b"\0"+fixed[-4:]))
bad("PNG_ZLIB_RESERVED_BLOCK",pack(3,5,b"\x78\x01\x07"+fixed[-4:]))
bad("PNG_STORED_NLEN_MISMATCH",pack(3,5,stored[:5]+bytes([stored[5]^1])+stored[6:]))
bad("PNG_STORED_TRUNCATED",pack(3,5,stored[:-7]+stored[-4:]))
bad("PNG_FIXED_TRUNCATED",pack(3,5,fixed[:-6]+fixed[-4:]))
bad("PNG_DYNAMIC_TRUNCATED",pack(w,h,dyn[:10]+dyn[-4:],2))
bad("PNG_INFLATE_UNDERFLOW",pack(3,5,compress(b"\0")))
bad("PNG_INFLATE_BOMB",pack(1,1,compress(bytes(100000))),4)
bad("PNG_INFLATE_STORED_OVERFLOW",pack(1,1,compress(bytes(20),0)),4)
# Hand-written DEFLATE malformed canonical trees / backreference.
class Bits:
    def __init__(self): self.bits=[]
    def write(self,x,n):self.bits += [(x>>i)&1 for i in range(n)]
    def code(self,x,n): self.bits += [(x>>(n-1-i))&1 for i in range(n)]
    def bytes(self):
        self.bits += [0]*((-len(self.bits))%8)
        return bytes(sum(v<<i for i,v in enumerate(self.bits[p:p+8])) for p in range(0,len(self.bits),8))
def zdef(b):return b"\x78\x01"+b.bytes()+bytes(4)
b=Bits();b.write(1,1);b.write(1,2);b.code(1,7);b.code(0,5)
bad("PNG_DEFLATE_BACKREF_BEFORE_OUTPUT",pack(1,1,zdef(b)))
b=Bits();b.write(1,1);b.write(2,2);b.write(0,5);b.write(0,5);b.write(0,4)
for _ in range(4):b.write(1,3)
bad("PNG_DEFLATE_OVERSUB_CODE_TREE",pack(1,1,zdef(b)))
b=Bits();b.write(1,1);b.write(2,2);b.write(0,5);b.write(0,5);b.write(0,4)
for x in [0,0,0,2]:b.write(x,3)
bad("PNG_DEFLATE_INCOMPLETE_CODE_TREE",pack(1,1,zdef(b)))
# Chunk-count safety guard, valid CRC many empty ancillary chunks.
bad("PNG_CHUNK_COUNT_LIMIT",S+head(1,1)+chunk(b"tEXt")*1024+chunk(b"IDAT",compress(bytes(5)))+chunk(b"IEND"),4)
# block-count guard: 1024 empty non-final stored blocks then one final.
blocks=b"\0\0\0\xff\xff"*1024+b"\x01\x05\0\xfa\xff"+bytes(5)
bad("PNG_DEFLATE_BLOCK_LIMIT",pack(1,1,b"\x78\x01"+blocks+struct.pack(">I",zlib.adler32(bytes(5)))),4)
# Emit fixture source compactly with u64 little-endian writes for full words.
src=['''Define png check with label as text and actual as whole number and expected as whole number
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
    Set work to 36000000
''']
for name,data,n,cap,status,w,h,colors,constant in vec:
    src.append(f'    # {name}')
    # Sparse repeated bytes compression via write loops for huge fixtures.
    i=0
    while i<len(data):
        if i+8<=len(data):
            word=data[i:i+8];v=int.from_bytes(word,"little",signed=True)
            j=i+8
            while j+8<=len(data) and data[j:j+8]==word:j+=8
            if j-i>=32:
                src.append(f'    Set p to {i}\n    While p is below {j}\n        Run mem write u64 with (src plus p),{v}\n        Increase p by 8\n    End while')
            else:
                for k in range(i,j,8):src.append(f'    Run mem write u64 with (src plus {k}),{v}')
            i=j
        else:
            src.append(f'    Run mem write u8 with (src plus {i}),{data[i]}');i+=1
    src.append('    Run mem write u32 with (dst minus 4),3735928559')
    src.append(f'    Run mem write u8 with (dst plus {min(cap,262144)}),165')
    src.append('    Run mem write u32 with (work minus 4),3735928559')
    src.append('    Run mem write u32 with (work plus 344064),3735928559')
    src.append('    Run mem write u64 with meta,123')
    src.append('    Run mem write u64 with (meta plus 8),123')
    src.append('    Run mem write u64 with (meta plus 16),123')
    # Guard at the first forbidden inflated byte when the image dimensions are known.
    rawbound=None
    if data.startswith(S) and len(data)>=33 and data[12:16]==b"IHDR":
        ww,hh,depth,ct,*_=struct.unpack(">IIBBBBB",data[16:29])
        bpp={0:1,2:3,4:2,6:4}.get(ct)
        if bpp and 1<=ww<=256 and 1<=hh<=256 and depth==8 and (ww*bpp+1)*hh<262400:
            rawbound=(ww*bpp+1)*hh
            src.append(f'    Run mem write u8 with (work plus 65536 plus {rawbound}),166')
    src.append(f'    Set rc to result of media decode extended with (src,{n},dst,{cap},table,meta,3,work)')
    src.append('    Set ok to 1')
    src.append(f'    If rc is not {status} or result of mem read u64 with (meta) is not {w} or result of mem read u64 with (meta plus 8) is not {h} or result of mem read u64 with (meta plus 16) is not {3 if status==1 else 0}\n        Set ok to 0\n    End if')
    # actual exact per-pixel comparison
    for i,col in enumerate(colors):
        src.append(f'    If result of mem read u32 with (dst plus {i*4}) is not {col}\n        Set ok to 0\n    End if')
    if constant is not None:
        src.append(f'    Set p to 0\n    While p is below {w*h}\n        If result of mem read u32 with (dst plus p multiplied by 4) is not {constant}\n            Set ok to 0\n        End if\n        Increase p by 1\n    End while')
    src.append(f'    If result of mem read u32 with (dst minus 4) is not 3735928559 or result of mem read u8 with (dst plus {min(cap,262144)}) is not 165 or result of mem read u32 with (work minus 4) is not 3735928559 or result of mem read u32 with (work plus 344064) is not 3735928559\n        Set ok to 0\n    End if')
    if rawbound is not None:
        src.append(f'    If result of mem read u8 with (work plus 65536 plus {rawbound}) is not 166\n        Set ok to 0\n    End if')
    src.append(f'    Run png check with "{name}",ok,1')
    src.append(f'    If ok is 0\n        Run uart puts with "  result-code="\n        Run uart put dec with rc\n        Run uart putln with ""\n    End if')
src.append('    Run uart putln with "PNG_VECTOR_DONE"\nEnd definition\n')
(P/'png_vectors.flow').write_text("\n".join(src));(P/'expected-count.txt').write_text(str(len(vec))+'\n')
print("PNG vectors:",len(vec), "dynamic bytes",len(dyn),"max bytes",len(maxz))
