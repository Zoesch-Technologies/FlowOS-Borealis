"""Recovery fixture generator: deterministic synthetic real JPEG + ffmpeg AVI."""
from pathlib import Path
from PIL import Image
import io,struct,subprocess,tempfile,json
P=Path(__file__).resolve().parent
def chunk(tag,data,pad=0):return tag+struct.pack("<I",len(data))+data+(bytes([pad]) if len(data)%2 else b"")
def listing(kind,*parts):return chunk(b"LIST",kind+b"".join(parts))
def riff(*parts):
    body=b"AVI "+b"".join(parts);return b"RIFF"+struct.pack("<I",len(body))+body
def jpeg(w,h,pix,mode="RGB",**opts):
    im=Image.new(mode,(w,h));im.putdata(pix);o=io.BytesIO();im.save(o,format="JPEG",**opts);return o.getvalue()
def reference(data):
    im=Image.open(io.BytesIO(data)).convert("RGB")
    return im.size,[0xff000000|r<<16|g<<8|b for r,g,b in im.getdata()]
def avih(w,h,n,scale,rate,flags=0,streams=1):
    return chunk(b"avih",struct.pack("<14I",scale*1000000//rate,0,0,flags,n,0,streams,0,w,h,0,0,0,0))
def strh(w,h,n,scale,rate,handler=b"MJPG",typ=b"vids"):
    return chunk(b"strh",struct.pack("<4s4sIHHIIIIIIIIhhhh",typ,handler,0,0,0,0,scale,rate,0,n,0,0,0,0,0,w,h))
def strf(w,h,codec=b"MJPG"):
    return chunk(b"strf",struct.pack("<IiiHH4sIiiII",40,w,h,1,24,codec,0,0,0,0,0))
def make(w,h,frames,scale=1,rate=5,idx=False,offset=0xffffffff):
    n=len(frames);flags=16 if idx else 0
    hdrl=listing(b"hdrl",avih(w,h,n,scale,rate,flags),listing(b"strl",strh(w,h,n,scale,rate),strf(w,h)))
    movi=listing(b"movi",*[chunk(b"00dc",x) for x in frames])
    parts=[hdrl,movi]
    if idx:parts.append(chunk(b"idx1",b"".join(struct.pack("<4sIII",b"00dc",16,offset,len(x)) for x in frames)))
    return riff(*parts)
def frames_from_avi(data):
    off=data.index(b"movi")+4;last=off+struct.unpack_from("<I",data,off-8)[0]-4;out=[]
    while off<last:
        tag=data[off:off+4];n=struct.unpack_from("<I",data,off+4)[0];assert tag==b"00dc"
        out.append(data[off+8:off+8+n]);off+=8+n+(n&1)
    return out
def change(d,p,b):return d[:p]+b+d[p+len(b):]
def tinygray(level):
    v=level-128;cat=abs(v).bit_length();value=format(v if v>=0 else v+(1<<cat)-1,f"0{cat}b") if cat else ""
    def mark(t,p):return b"\xff"+bytes([t])+struct.pack(">H",len(p)+2)+p
    app=b"JFIF\0\1\1\0\0\1\0\1\0\0"
    dqt=b"\0"+bytes([8])*64;sof=bytes([8])+struct.pack(">HHB",1,1,1)+b"\1\x11\0"
    dht=b"\0\1"+bytes(15)+bytes([cat])+b"\x10\1"+bytes(15)+b"\0"
    sos=b"\1\1\0\0\x3f\0";bits="0"+value+"0";bits+="1"*((-len(bits))%8)
    data=bytes(int(bits[i:i+8],2) for i in range(0,len(bits),8)).replace(b"\xff",b"\xff\0")
    return b"\xff\xd8"+mark(0xe0,app)+mark(0xdb,dqt)+mark(0xc0,sof)+mark(0xc4,dht)+mark(0xda,sos)+data+b"\xff\xd9"
vec=[]
def good(name,data,w,h,scale,rate,frames,tol=3,seeks=None):
    refs=[]
    for f in frames:
        size,pix=reference(f);assert size==(w,h);refs.append(pix)
    vec.append(dict(name=name,data=data,n=len(data),cap=262144,status=1,w=w,h=h,scale=scale,rate=rate,refs=refs,tol=tol,seeks=[len(frames)-1,0] if seeks is None else seeks))
def bad(name,data,status=3,cap=262144,n=None):
    vec.append(dict(name=name,data=data,n=len(data) if n is None else n,cap=cap,status=status,w=0,h=0,scale=0,rate=0,refs=[],tol=0,seeks=[]))
with tempfile.TemporaryDirectory() as t:
    out=Path(t)/"test.avi"
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc=size=32x24:rate=3:duration=1","-c:v","mjpeg","-pix_fmt","yuvj444p","-threads","1","-an","-y",str(out)],check=True)
    actual=out.read_bytes()
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(out)]))["streams"][0]
    assert probe["codec_name"]=="mjpeg" and probe["width"]==32 and probe["height"]==24 and probe["nb_frames"]=="3" and probe["time_base"]=="1/3"
actualframes=frames_from_avi(actual)
good("AVI_FFMPEG_MJPEG_FRAME_SEEK",actual,32,24,1,3,actualframes,3,[1,2,0])
fs=[jpeg(5,3,[(r,g,b)]*15,quality=90,subsampling=0) for r,g,b in [(200,10,20),(10,150,60),(40,40,180)]]
base=make(5,3,fs,1001,30000,True)
good("AVI_RATIONAL_TIME_AND_IGNORE_IDX",base,5,3,1001,30000,fs,3,[2,1,0])
good("AVI_NO_IDX_REQUIRED",make(5,3,fs),5,3,1,5,fs,3,[2,0])
tiny=[tinygray(42+i) for i in range(64)]
good("AVI_MAX_64_FRAMES",make(1,1,tiny,1,10),1,1,1,10,tiny,1,[63,32,0])
ai=base.index(b"avih")+8;sh=base.index(b"strh")+8;sf=base.index(b"strf")+8;mi=base.index(b"movi")+4;idx=base.index(b"idx1")
bad("AVI_BAD_RIFF",b"RIFX"+base[4:],2)
bad("AVI_AVIX_UNSUPPORTED",change(base,8,b"AVIX"),2)
bad("AVI_SIZE_MISMATCH",change(base,4,struct.pack("<I",0xffffffff)))
bad("AVI_TRUNCATED",base[:-1])
bad("AVI_TRAILING",base+b"\0")
bad("AVI_INPUT_CAP",base,4,n=65537)
bad("AVI_DST_CAP",base,4,cap=59)
bad("AVI_AUDIO_STREAMS",change(base,ai+24,struct.pack("<I",2)),2)
bad("AVI_MUST_USE_IDX",change(base,ai+12,struct.pack("<I",32)),2)
bad("AVI_FRAME_COUNT_ZERO",change(base,ai+16,bytes(4)),4)
bad("AVI_FRAME_COUNT_OVER",change(base,ai+16,struct.pack("<I",65)),4)
bad("AVI_MAIN_WIDTH_OVER",change(base,ai+32,struct.pack("<I",257)),4)
bad("AVI_NEGATIVE_STREAM_HEIGHT",change(base,sf+8,struct.pack("<i",-3)),4)
bad("AVI_STREAM_DIMS_MISMATCH",change(base,sf+4,struct.pack("<I",6)))
bad("AVI_STREAM_LENGTH_MISMATCH",change(base,sh+32,struct.pack("<I",2)))
bad("AVI_TIMEBASE_ZERO",change(base,sh+20,bytes(4)),4)
bad("AVI_TIMEBASE_RATE_OVER",change(base,sh+24,struct.pack("<I",0xffffffff)),4)
bad("AVI_TIMEBASE_MAIN_MISMATCH",change(base,ai,struct.pack("<I",1)))
bad("AVI_OTHER_CODEC_HANDLER",change(base,sh+4,b"H264"),2)
bad("AVI_OTHER_CODEC_FORMAT",change(base,sf+16,b"XVID"),2)
bad("AVI_AUDIO_STREAM_TYPE",change(base,sh,b"auds"),2)
bad("AVI_FIXED_SAMPLE_SIZE",change(base,sh+44,struct.pack("<I",1)),2)
bad("AVI_FRAME_CHUNK_OVERFLOW",change(base,mi+4,struct.pack("<I",0xffffffff)))
bad("AVI_WRONG_STREAM_CHUNK",change(base,mi,b"01dc"),2)
bad("AVI_WRONG_JPEG_MAGIC",change(base,mi+8,b"XX"))
bad("AVI_BAD_IDX_SHAPE",change(base,idx+4,struct.pack("<I",16)))
bad("AVI_HASIDX_WITHOUT_INDEX",change(base[:idx],4,struct.pack("<I",idx-8)))
bad("AVI_REC_NESTING_UNSUPPORTED",riff(listing(b"hdrl",avih(5,3,3,1,5),listing(b"strl",strh(5,3,3,1,5),strf(5,3))),listing(b"movi",listing(b"rec ",*[chunk(b"00dc",x) for x in fs]))),2)
bad("AVI_ODML_UNSUPPORTED",riff(listing(b"hdrl",avih(5,3,3,1,5),listing(b"strl",strh(5,3,3,1,5),strf(5,3)),listing(b"odml")),listing(b"movi",*[chunk(b"00dc",x) for x in fs])),2)
bad("AVI_DUPLICATE_MOVI",riff(listing(b"hdrl",avih(5,3,3,1,5),listing(b"strl",strh(5,3,3,1,5),strf(5,3))),listing(b"movi",*[chunk(b"00dc",x) for x in fs]),listing(b"movi",*[chunk(b"00dc",x) for x in fs])))
bad("AVI_NO_MOVI",riff(listing(b"hdrl",avih(5,3,3,1,5),listing(b"strl",strh(5,3,3,1,5),strf(5,3)))))
bad("AVI_FIRST_FRAME_DIMS_MISMATCH",make(5,3,[tiny[0],fs[0]]))
bad("AVI_FIRST_FRAME_CORRUPT",make(5,3,[b"\xff\xd8XX\xff\xd9",fs[0]]))
bad("AVI_TOP_CHUNK_LIMIT",riff(*([chunk(b"JUNK",b"")]*129)),4)
good("AVI_LATER_CORRUPT_FRAME",make(5,3,[fs[0],b"\xff\xd8XX\xff\xd9"]),5,3,1,5,[fs[0],fs[0]],3,[]);vec[-1]["badseek"]=1
good("AVI_LATER_FRAME_DIM_MISMATCH",make(5,3,[fs[0],tiny[0]]),5,3,1,5,[fs[0],fs[0]],3,[]);vec[-1]["badseek"]=1
good("AVI_LATER_FRAME_LARGER_CAP_GUARD",make(1,1,[tiny[0],fs[0]]),1,1,1,5,[tiny[0],tiny[0]],3,[]);vec[-1]["badseek"]=1;vec[-1]["badseek_status"]=4
good("AVI_INDEX_ENTRY_TAMPER_GUARD",make(5,3,fs),5,3,1,5,fs,3,[]);vec[-1]["tamper"]=True
src=['''Define avi test check with label as text and actual as whole number and expected as whole number
    If actual is expected
        Run uart puts with "PASS "
    Otherwise
        Run uart puts with "FAIL "
    End if
    Run uart putln with label
End definition
Define avi close pixel with got as whole number and want as whole number and tolerance as whole number returning whole number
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
def addpix(pixels,tol):
    if len(set(pixels))==1:
        src.append(f'    Set p to 0\n    While p is below {len(pixels)}\n        If result of avi close pixel with ((result of mem read u32 with (dst plus p multiplied by 4)),{pixels[0]},{tol}) is 0\n            Increase errors by 1\n        End if\n        Increase p by 1\n    End while')
    else:
        for i,col in enumerate(pixels):src.append(f'    If result of avi close pixel with ((result of mem read u32 with (dst plus {i*4})),{col},{tol}) is 0\n        Increase errors by 1\n    End if')
for v in vec:
    name,data,n,cap,status=(v[k] for k in ("name","data","n","cap","status"))
    w,h,sc,ra,refs,tol=(v[k] for k in ("w","h","scale","rate","refs","tol"))
    frames=len(refs);duration=frames*sc*1000//ra if ra else 0
    src.append(f'    # {name}');i=0
    while i<len(data):
        if i+8<=len(data):
            word=data[i:i+8];q=int.from_bytes(word,"little",signed=True);j=i+8
            while j+8<=len(data) and data[j:j+8]==word:j+=8
            if j-i>=32:src.append(f'    Set p to {i}\n    While p is below {j}\n        Run mem write u64 with (src plus p),{q}\n        Increase p by 8\n    End while')
            else:
                for k in range(i,j,8):src.append(f'    Run mem write u64 with (src plus {k}),{q}')
            i=j
        else:src.append(f'    Run mem write u8 with (src plus {i}),{data[i]}');i+=1
    for off in [0,8,16,32,40,48,56,64,72,80]:src.append(f'    Run mem write u64 with (meta plus {off}),123')
    src.append('    Run mem write u64 with (meta plus 24),99')
    src.append('    Run mem write u64 with (meta plus 88),12345')
    src.append('    Run mem write u32 with (dst minus 4),3735928559')
    guard=min(cap,262144) if status!=1 else w*h*4
    src.append(f'    Run mem write u8 with (dst plus {guard}),165')
    src.append('    Run mem write u32 with (work minus 4),3735928559')
    src.append('    Run mem write u32 with (work plus 18000),3735928559')
    src.append(f'    Set rc to result of media decode extended with (src,{n},dst,{cap},table,meta,6,work)')
    src.append('    Set openrc to rc\n    Set ok to 1\n    Set errors to 0')
    vals=[w,h,6 if status==1 else 0,frames,sc,ra,0,0,duration,n if status==1 else 0]
    cond=' or '.join(f'result of mem read u64 with (meta plus {off}) is not {x}' for off,x in zip([0,8,16,32,40,48,56,64,72,80],vals))
    src.append(f'    If rc is not {status} or {cond}\n        Set ok to 0\n    End if')
    if refs:
        addpix(refs[0],tol)
        for f in v["seeks"]:
            src.append(f'    Set rc to result of media avi seek with (src,{n},dst,{cap},work,meta,{f})')
            ts=f*sc*1000//ra
            src.append(f'    If rc is not 1 or result of mem read u64 with (meta plus 56) is not {f} or result of mem read u64 with (meta plus 64) is not {ts}\n        Set ok to 0\n    End if')
            addpix(refs[f],tol)
        if v["seeks"]:
            f=v["seeks"][-1]
            src.append(f'    Set rc to result of media avi seek with (src,{n},dst,{cap},work,meta,{frames})\n    If rc is not 4 or result of mem read u64 with (meta plus 56) is not {f}\n        Set ok to 0\n    End if')
            src.append(f'    Set rc to result of media avi seek with (src,{n},dst,{cap},work,meta,-1)\n    If rc is not 4 or result of mem read u64 with (meta plus 56) is not {f}\n        Set ok to 0\n    End if')
            addpix(refs[f],tol)
        if "badseek" in v or v.get("tamper"):
            if v.get("tamper"):src.append('    Run mem write u64 with (work plus 16512 plus 16),65536')
            src.append(f'    Set rc to result of media avi seek with (src,{n},dst,{cap},work,meta,1)\n    If rc is not {v.get("badseek_status",3)} or result of mem read u64 with (meta plus 16) is not 0 or result of mem read u64 with (meta plus 32) is not 0\n        Set ok to 0\n    End if')
    src.append(f'    If errors is not 0 or result of mem read u32 with (dst minus 4) is not 3735928559 or result of mem read u8 with (dst plus {guard}) is not 165 or result of mem read u32 with (work minus 4) is not 3735928559 or result of mem read u32 with (work plus 18000) is not 3735928559 or result of mem read u64 with (meta plus 24) is not 99 or result of mem read u64 with (meta plus 88) is not 12345\n        Set ok to 0\n    End if')
    src.append(f'    Run avi test check with "{name}",ok,1')
    src.append('    If ok is 0\n        Run uart puts with " open-rc="\n        Run uart put dec with openrc\n        Run uart puts with " rc="\n        Run uart put dec with rc\n        Run uart puts with " pixel-errors="\n        Run uart put dec with errors\n        Run uart putln with ""\n    End if')
src.append('    Run uart putln with "AVI_VECTOR_DONE"\nEnd definition\n')
(P/'avi_vectors.flow').write_text("\n".join(src));(P/'avi-expected-count.txt').write_text(str(len(vec))+'\n')
print("AVI vectors",len(vec), "tiny pair bytes",len(make(1,1,tiny[:2])))
