"""Synthetic JPEG encodes and independent libjpeg/Pillow decoded pixel references."""
from pathlib import Path
from PIL import Image
import io,struct,random
P=Path(__file__).resolve().parent
vec=[]
def encode(w,h,mode,pix,**opts):
    im=Image.new(mode,(w,h));im.putdata(pix)
    b=io.BytesIO();im.save(b,format='JPEG',**opts)
    return b.getvalue()
def reference(data):
    im=Image.open(io.BytesIO(data)).convert('RGB')
    return im.size,[255<<24|r<<16|g<<8|b for r,g,b in im.getdata()]
def good(name,data,tol=2,const=False):
    (w,h),pixels=reference(data)
    if const:
        assert len(set(pixels))==1
        pixels=[pixels[0]]
    vec.append((name,data,len(data),262144,1,w,h,pixels,tol,const))
def bad(name,data,status=3,cap=262144,n=None):
    vec.append((name,data,len(data) if n is None else n,cap,status,0,0,[],0,False))
def segments(data):
    pos=2;out=[]
    while pos<len(data):
        start=pos;assert data[pos]==255
        while data[pos]==255:pos+=1
        marker=data[pos];pos+=1
        size=struct.unpack(">H",data[pos:pos+2])[0]
        body=pos+2;end=pos+size
        out.append((marker,start,body,end))
        pos=end
        if marker==0xda:break
    return out
def segment(data,tag):return next(x for x in segments(data) if x[0]==tag)
def change(data,pos,blob):return data[:pos]+blob+data[pos+len(blob):]
def drop(data,tag):
    _,a,b,c=segment(data,tag);return data[:a]+data[c:]
def insert(data,tag,body):
    return data[:2]+b"\xff"+bytes([tag])+struct.pack(">H",len(body)+2)+body+data[2:]
# Non-aligned dimensions, AC/DC variation, standard/optimized Huffman tables.
gray=encode(13,9,'L',[(x*47+y*67)%256 for y in range(9) for x in range(13)],quality=87)
good('JPEG_GRAY_DCT_AC_DC',gray,2)
good('JPEG_GRAY_OPT_HUFFMAN',encode(9,11,'L',[(x*11+y*31)%256 for y in range(11) for x in range(9)],quality=75,optimize=True),2)
good('JPEG_GRAY_CONSTANT',encode(1,1,'L',[17],quality=95),1)
color=encode(13,11,'RGB',[(x*31%256,y*31%256,(x*13+y*17)%256) for y in range(11) for x in range(13)],quality=90,subsampling=0)
good('JPEG_YCBCR_444',color,3)
good("JPEG_ADOBE_YCBCR",insert(drop(color,0xe0),0xee,b"Adobe"+bytes(6)+b"\1"),3)
bad("JPEG_COLOR_UNDECLARED",drop(color,0xe0),2)

good('JPEG_YCBCR_444_OPT',encode(17,9,'RGB',[(x*13%256,y*27%256,(x+y)*7%256) for y in range(9) for x in range(17)],quality=66,subsampling=0,optimize=True),3)
# Chroma nearly constant, but varying luminance across MCU boundaries. Pillow
# uses fancy chroma upsample whereas native nearest differs in general.
smooth=[(40+(x+y)%70,70+(x+y)%70,110+(x+y)%70) for y in range(19) for x in range(21)]
good('JPEG_YCBCR_422',encode(21,19,'RGB',smooth,quality=90,subsampling=1),4)
good('JPEG_YCBCR_420',encode(21,19,'RGB',smooth,quality=90,subsampling=2,optimize=True),4)
good('JPEG_YCBCR_420_FLAT_MAX',encode(256,256,'RGB',[(34,90,170)]*65536,quality=80,subsampling=2,optimize=True),3,True)
good('JPEG_GRAY_MAX',encode(256,256,'L',[203]*65536,quality=80,optimize=True),1,True)
# Hand-built valid serial syntax for sampling/entropy edge cases; independent
# libjpeg decoder remains the pixel oracle.
def marker(tag,body):return b"\xff"+bytes([tag])+struct.pack(">H",len(body)+2)+body
def bitstream(bits,pad=True):
    if pad:bits += "1"*((-len(bits))%8)
    return bytes(int(bits[i:i+8],2) for i in range(0,len(bits),8)).replace(b"\xff",b"\xff\0")
def handcrafted(w,h,sampling,dc_counts,dc_syms,ac_counts,ac_syms,entropy,quant=1):
    cc=len(sampling)
    app=b"JFIF\0\1\1\0\0\1\0\1\0\0"
    sof=bytes([8])+struct.pack(">HHB",h,w,cc)+b"".join(bytes([i+1,v,0]) for i,v in enumerate(sampling))
    dht=b"\0"+bytes(dc_counts)+bytes(dc_syms)+b"\x10"+bytes(ac_counts)+bytes(ac_syms)
    sos=bytes([cc])+b"".join(bytes([i+1,0]) for i in range(cc))+b"\0\x3f\0"
    return b"\xff\xd8"+marker(0xe0,app)+marker(0xdb,b"\0"+bytes([quant])*64)+marker(0xc0,sof)+marker(0xc4,dht)+marker(0xda,sos)+entropy+b"\xff\xd9"
one=[1]+[0]*15
two=[0,2]+[0]*14
tiny=handcrafted(1,1,[0x11],one,[0],one,[0],bitstream("00"))
good("JPEG_MINIMAL_SINGLE_SYMBOL",tiny,0)
# DC category 7, canonical code 01; sign bits encode negative value.
def diffblock(v):
    if v==0:return "000"
    assert 64<=abs(v)<=127
    return "01"+format(v if v>=0 else v+127,"07b")+"0"
good("JPEG_HANDCRAFT_440",handcrafted(8,16,[0x12,0x11,0x11],two,[0,7],one,[0],bitstream("".join(diffblock(v) for v in [64,-64,-64,64])),8),2)
good("JPEG_HANDCRAFT_420_COLOR_BLOCKS",handcrafted(16,16,[0x22,0x11,0x11],two,[0,7],one,[0],bitstream("".join(diffblock(v) for v in [64,-64,64,-64,-64,64])),8),2)
good("JPEG_HANDCRAFT_422_COLOR_BLOCKS",handcrafted(16,8,[0x21,0x11,0x11],two,[0,7],one,[0],bitstream("".join(diffblock(v) for v in [64,-64,-64,64])),8),2)
bad("JPEG_BAD_ENTROPY_PADDING",handcrafted(1,1,[0x11],one,[0],one,[0],b"\0"))
bad("JPEG_NO_MATCH_HUFF_CODE",handcrafted(1,1,[0x11],one,[0],one,[0],b"\x80"))
bad("JPEG_DC_PREDICTOR_OVERFLOW",handcrafted(16,8,[0x11],one,[11],one,[0],bitstream("0"+"1"*11+"0"+"0"+"1"*11+"0")))
bad("JPEG_AC_ZRL_OVERRUN",handcrafted(1,1,[0x11],one,[0],one,[240],bitstream("00000")))
bad("JPEG_AC_RUN_OVERRUN",handcrafted(1,1,[0x11],one,[0],one,[0xf1],bitstream("0"+"01"*4)))
# A gradient varying all color components at a low rate exercises sampling
# across MCUs with bounded difference from libjpeg fancy upsampling.
smoothcolor=[(35+x*3+y,80+x+y*2,100+x*2+y*3) for y in range(19) for x in range(21)]
good("JPEG_422_GRADIENT_CHROMA",encode(21,19,'RGB',smoothcolor,quality=95,subsampling=1),5)
good("JPEG_420_GRADIENT_CHROMA",encode(21,19,'RGB',smoothcolor,quality=95,subsampling=2),6)
# Several independent pixel patterns and quantization settings.
rng=random.Random(441)
for i in range(6):
    w=7+i;h=5+i;pix=[(rng.randrange(256),rng.randrange(256),rng.randrange(256)) for _ in range(w*h)]
    good(f'JPEG_CORPUS_{i}',encode(w,h,'RGB',pix,quality=[30,50,75,85,95,100][i],subsampling=0,optimize=bool(i%2)),3)
# Explicit marker/table mutations.
_,sofstart,sof,sofend=segment(color,0xc0);_,dqtstart,dqt,dqtend=segment(color,0xdb);_,dhtstart,dht,dhtend=segment(color,0xc4);_,sosstart,sos,sosend=segment(color,0xda)
bad('JPEG_WRONG_SOI',b'XX'+color[2:])
bad('JPEG_TRUNCATED_HEADER',color[:18])
bad('JPEG_TRUNCATED_ENTROPY',color[:-8]+b'\xff\xd9')
bad('JPEG_MISSING_EOI',color[:-2])
bad('JPEG_TRAILING_DATA',color+b'\0')
bad('JPEG_INVALID_EOI',color[:-1]+b'\xd8')
bad('JPEG_SEGMENT_LEN_TOO_SMALL',change(color,dqtstart+2,b'\0\1'))
bad('JPEG_SEGMENT_LEN_OVERFLOW',change(color,dqtstart+2,b'\xff\xff'))
bad('JPEG_QUANT_ZERO',change(color,dqt+1,b'\0'))
bad('JPEG_QUANT_16BIT_UNSUPPORTED',change(color,dqt,b'\x10'),2)
bad('JPEG_QUANT_ID',change(color,dqt,b'\x04'))
bad('JPEG_MISSING_QUANT',drop(color,0xdb))
bad('JPEG_HUFF_OVERSUB',change(color,dht+1,b'\x03'))
bad('JPEG_HUFF_BAD_ID',change(color,dht,b'\x04'))
bad('JPEG_HUFF_INVALID_DC_SYMBOL',change(color,dht+17,b'\x0c'))
bad('JPEG_HUFF_TRUNCATED',change(color,dhtstart+2,b'\0\x13'))
bad('JPEG_MISSING_HUFF',drop(color,0xc4))
bad('JPEG_DUPLICATE_SOF',color[:sofend]+color[sofstart:sofend]+color[sofend:])
bad('JPEG_12BIT',change(color,sof,b'\x0c'),2)
bad('JPEG_ZERO_HEIGHT',change(color,sof+1,b'\0\0'),4)
bad('JPEG_OVERSIZE_WIDTH',change(color,sof+3,b'\x01\x01'),4)
bad('JPEG_SIZE_MAX_U16',change(color,sof+3,b'\xff\xff'),4)
bad('JPEG_SMALL_DST',color,4,cap=13*11*4-1)
bad('JPEG_INPUT_MAX',color,4,n=65537)
bad('JPEG_BAD_SAMPLING',change(color,sof+7,b'\x00'))
bad('JPEG_UNSUPPORTED_SAMPLING',change(color,sof+7,b'\x41'),2)
bad('JPEG_CHROMA_SAMPLING',change(color,sof+10,b'\x21'),2)
bad('JPEG_RGB_ID_UNSUPPORTED',change(color,sof+6,b'R'),2)
bad('JPEG_BAD_TABLE_SELECT',change(color,sos+2,b'\x40'))
bad('JPEG_UNSUPPORTED_SCAN_ORDER',change(color,sos+1,b'\x02'),2)
bad('JPEG_SPECTRAL_UNSUPPORTED',change(color,sosend-2,b'\x20'),2)
bad('JPEG_RESTART_UNSUPPORTED',insert(color,0xdd,b'\0\1'),2)
bad('JPEG_RESTART_IN_ENTROPY',color[:sosend]+b'\xff\xd0'+color[sosend:])
bad('JPEG_PROGRESSIVE',encode(8,8,'RGB',[(50,100,150)]*64,quality=85,progressive=True),2)
bad('JPEG_ARITHMETIC_MARKER',change(color,sofstart+1,b'\xc9'),2)
bad('JPEG_CMYK',encode(8,8,'CMYK',[(1,2,3,4)]*64,quality=75),2)
bad('JPEG_ADOBE_RGB_UNSUPPORTED',insert(color,0xee,b'Adobe'+bytes(6)+b'\0'),2)
bad('JPEG_SEGMENT_COUNT_LIMIT',color[:2]+b'\xff\xfe\0\2'*256+color[2:],4)
# A malformed marker within entropy must not be treated as data.
bad('JPEG_MARKER_IN_ENTROPY',color[:sosend]+b'\xff\xe1'+color[sosend:])
src=['''Define jpeg check with label as text and actual as whole number and expected as whole number
    If actual is expected
        Run uart puts with "PASS "
    Otherwise
        Run uart puts with "FAIL "
    End if
    Run uart putln with label
End definition
Define jpeg close pixel with got as whole number and want as whole number and tolerance as whole number returning whole number
    If result of bshr with (got,24) is not 255
        Return 0
    End if
    Set shiftval to 0
    Repeat 3 times
        Set aa to result of band with ((result of bshr with (got,shiftval)),255)
        Set bb to result of band with ((result of bshr with (want,shiftval)),255)
        If aa minus bb is greater than tolerance or bb minus aa is greater than tolerance
            Return 0
        End if
        Increase shiftval by 8
    End repeat
    Return 1
End definition
Define kernel main
    Run pi uart0 init
    Set src to 33558528
    Set dst to 34607104
    Set table to 35000000
    Set meta to 35001000
    Set work to 36000000
''']
for name,data,n,cap,status,w,h,pixels,tol,const in vec:
    src.append(f'    # {name}')
    for i in range(0,len(data),8):
        raw=data[i:i+8]
        if len(raw)==8:src.append(f'    Run mem write u64 with (src plus {i}),{int.from_bytes(raw,"little",signed=True)}')
        else:
            for j,v in enumerate(raw):src.append(f'    Run mem write u8 with (src plus {i+j}),{v}')
    src.append('    Run mem write u32 with (dst minus 4),3735928559')
    src.append(f'    Run mem write u8 with (dst plus {min(cap,262144)}),165')
    src.append('    Run mem write u32 with (work minus 4),3735928559')
    src.append('    Run mem write u32 with (work plus 13000),3735928559')
    src.append('    Run mem write u64 with meta,123')
    src.append('    Run mem write u64 with (meta plus 8),123')
    src.append('    Run mem write u64 with (meta plus 16),123')
    src.append(f'    Set rc to result of media decode extended with (src,{n},dst,{cap},table,meta,4,work)')
    src.append('    Set ok to 1\n    Set errors to 0')
    src.append(f'    If rc is not {status} or result of mem read u64 with (meta) is not {w} or result of mem read u64 with (meta plus 8) is not {h} or result of mem read u64 with (meta plus 16) is not {4 if status==1 else 0}\n        Set ok to 0\n    End if')
    if const:
        src.append(f'    Set p to 0\n    While p is below {w*h}\n        If result of jpeg close pixel with ((result of mem read u32 with (dst plus p multiplied by 4)),{pixels[0]},{tol}) is 0\n            Increase errors by 1\n        End if\n        Increase p by 1\n    End while')
    else:
        for i,col in enumerate(pixels):
            src.append(f'    If result of jpeg close pixel with ((result of mem read u32 with (dst plus {i*4})),{col},{tol}) is 0\n        Increase errors by 1\n    End if')
    src.append(f'    If errors is not 0 or result of mem read u32 with (dst minus 4) is not 3735928559 or result of mem read u8 with (dst plus {min(cap,262144)}) is not 165 or result of mem read u32 with (work minus 4) is not 3735928559 or result of mem read u32 with (work plus 13000) is not 3735928559\n        Set ok to 0\n    End if')
    src.append(f'    Run jpeg check with "{name}",ok,1')
    src.append('    If ok is 0\n        Run uart puts with " rc="\n        Run uart put dec with rc\n        Run uart puts with " pixels-outside-tolerance="\n        Run uart put dec with errors\n        Run uart putln with ""\n    End if')
src.append('    Run uart putln with "JPEG_VECTOR_DONE"\nEnd definition\n')
(P/'jpeg_vectors.flow').write_text("\n".join(src));(P/'expected-count.txt').write_text(str(len(vec))+'\n')
print("JPEG vectors",len(vec))
