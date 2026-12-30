"""Independent synthetic WAV/PCM vectors, exact PCM16 conversion expectations."""
import struct,io,wave
from pathlib import Path
P=Path(__file__).resolve().parent
vec=[]
def chunk(tag,data,pad=0):
    return tag+struct.pack("<I",len(data))+data+(bytes([pad]) if len(data)%2 else b"")
def riff(chunks,signature=b"RIFF"):
    body=b"WAVE"+b"".join(chunks)
    return signature+struct.pack("<I",len(body))+body
def fmt(ch,rate,bits,tag=1,align=None,byterate=None,extra=b""):
    align=ch*(bits//8) if align is None else align
    byterate=rate*align if byterate is None else byterate
    return chunk(b"fmt ",struct.pack("<HHIIHH",tag,ch,rate,byterate,align,bits)+extra)
def payload(values,bits):
    if bits==8:return bytes(values)
    return b"".join(int(v).to_bytes(bits//8,"little",signed=True) for v in values)
def make(ch,rate,bits,values,extras=(),fmt_extra=b""):
    return riff([fmt(ch,rate,bits,extra=fmt_extra),*extras,chunk(b"data",payload(values,bits))])
def expected(ch,rate,bits,values):
    pcm=[(v-128)*256 if bits==8 else v>>(bits-16) for v in values]
    frames=len(values)//ch
    return [rate,ch,5,bits,frames,frames*1000//rate,len(pcm)*2,max(map(abs,pcm))],pcm
def good(name,data,ch,rate,bits,values,cap=262144,constant=False):
    meta,pcm=expected(ch,rate,bits,values)
    vec.append((name,data,len(data),cap,1,meta,pcm,constant))
def bad(name,data,status=3,cap=262144,n=None):
    vec.append((name,data,len(data) if n is None else n,cap,status,[0]*8,[],False))
def change(data,pos,blob):return data[:pos]+blob+data[pos+len(blob):]
# Python wave writer independently creates real PCM16 stereo container.
vals=[-32768,32767,-12345,12345,0,1,-1,555]
buf=io.BytesIO()
with wave.open(buf,'wb') as f:
    f.setnchannels(2);f.setsampwidth(2);f.setframerate(44100);f.writeframes(payload(vals,16))
real=buf.getvalue()
good("WAV_PYTHON_STEREO16",real,2,44100,16,vals)
good("WAV_MONO8_ODD_PAD",make(1,8000,8,[0,128,255]),1,8000,8,[0,128,255],cap=6)
good("WAV_STEREO8",make(2,22050,8,[0,255,127,128,240,17]),2,22050,8,[0,255,127,128,240,17])
v24=[-8388608,8388607,-1,1,-257,257,0,65535,-65535]
good("WAV_MONO24_TRUNCATION",make(1,48000,24,v24),1,48000,24,v24)
v32=[-2147483648,2147483647,-1,1,-65537,65537,0,16777215]
good("WAV_STEREO32_TRUNCATION",make(2,48000,32,v32),2,48000,32,v32)
good("WAV_FMT18_EMPTY_EXTENSION",make(1,16000,16,[1,-1,123,456],fmt_extra=b"\0\0"),1,16000,16,[1,-1,123,456])
good("WAV_UNKNOWN_CHUNKS_SKIP",riff([chunk(b"JUNK",b"abc"),fmt(1,8000,16),chunk(b"LIST",b"meta"),chunk(b"data",payload([1,2,-3],16)),chunk(b"note",b"zzz")]),1,8000,16,[1,2,-3])
good("WAV_DURATION_123MS",make(1,8000,8,[129]*984),1,8000,8,[129]*984,constant=True)
large=make(1,8000,8,[0]*65492)
assert len(large)==65536
good("WAV_MAX_FILE_PCM16_ALL_SAMPLES",large,1,8000,8,[0]*65492,constant=True)
base=make(1,8000,16,[1,2])
bad("WAV_WRONG_RIFF",change(base,0,b"RIFX"),2)
bad("WAV_RF64_UNSUPPORTED",change(base,0,b"RF64"),2)
bad("WAV_WRONG_FORM",change(base,8,b"AVI "),2)
bad("WAV_SHORT_HEADER",base[:11],4)
bad("WAV_SIZE_TOO_LARGE",change(base,4,struct.pack("<I",0xffffffff)))
bad("WAV_SIZE_TOO_SMALL",change(base,4,struct.pack("<I",len(base)-9)))
bad("WAV_TRUNCATED_DATA",base[:-1])
bad("WAV_TRAILING_GARBAGE",base+b"\0")
bad("WAV_TRAILING_CHUNK_HEADER",riff([fmt(1,8000,16),chunk(b"data",b"\0\0"),b"abc"]))
bad("WAV_CHUNK_SIZE_U32_OVERFLOW",change(base,16,struct.pack("<I",0xffffffff)))
bad("WAV_FMT_MISSING",riff([chunk(b"data",b"\0\0")]))
bad("WAV_DATA_BEFORE_FMT",riff([chunk(b"data",b"\0\0"),fmt(1,8000,16)]))
bad("WAV_DATA_MISSING",riff([fmt(1,8000,16)]))
bad("WAV_FMT_DUPLICATE",riff([fmt(1,8000,16),fmt(1,8000,16),chunk(b"data",b"\0\0")]))
bad("WAV_DATA_DUPLICATE",riff([fmt(1,8000,16),chunk(b"data",b"\0\0"),chunk(b"data",b"\0\0")]))
bad("WAV_FMT_SHORT",riff([chunk(b"fmt ",bytes(15)),chunk(b"data",b"\0\0")]))
bad("WAV_FLOAT_UNSUPPORTED",riff([fmt(1,8000,32,tag=3),chunk(b"data",bytes(4))]),2)
bad("WAV_EXTENSIBLE_UNSUPPORTED",riff([fmt(2,48000,24,tag=65534,extra=bytes(24)),chunk(b"data",bytes(6))]),2)
bad("WAV_ADPCM_UNSUPPORTED",riff([fmt(1,8000,16,tag=2),chunk(b"data",bytes(2))]),2)
bad("WAV_FMT_LONG_UNSUPPORTED",riff([fmt(1,8000,16,extra=bytes(4)),chunk(b"data",bytes(2))]),2)
bad("WAV_FMT18_NONZERO_EXTENSION",riff([fmt(1,8000,16,extra=b"\1\0"),chunk(b"data",bytes(2))]),2)
bad("WAV_ZERO_CHANNELS",riff([fmt(0,8000,16),chunk(b"data",bytes(2))]),2)
bad("WAV_3_CHANNELS",riff([fmt(3,8000,16),chunk(b"data",bytes(6))]),2)
bad("WAV_RATE_LOW",riff([fmt(1,7999,16),chunk(b"data",bytes(2))]),2)
bad("WAV_RATE_HIGH",riff([fmt(1,48001,16),chunk(b"data",bytes(2))]),2)
bad("WAV_BITS_UNSUPPORTED",riff([fmt(1,8000,12),chunk(b"data",bytes(2))]),2)
bad("WAV_BAD_ALIGN",riff([fmt(1,8000,16,align=4),chunk(b"data",bytes(4))]))
bad("WAV_BAD_BYTERATE",riff([fmt(1,8000,16,byterate=1),chunk(b"data",bytes(2))]))
bad("WAV_EMPTY_DATA",riff([fmt(1,8000,16),chunk(b"data",b"")]))
bad("WAV_INCOMPLETE_FRAME",riff([fmt(2,8000,16),chunk(b"data",bytes(2))]))
bad("WAV_NONZERO_ODD_PAD",riff([fmt(1,8000,8),chunk(b"data",b"\0",pad=255)]))
x=make(1,8000,8,[1,2,3]);x=change(x[:-1],4,struct.pack("<I",len(x)-9))
bad("WAV_MISSING_ODD_PAD",x)
bad("WAV_CHUNK_COUNT_BOUND",riff([chunk(b"JUNK",b"")]*256+[fmt(1,8000,16),chunk(b"data",b"\0\0")]),4)
bad("WAV_OUTPUT_CAP",base,4,cap=3)
bad("WAV_INPUT_CAP",base,4,n=65537)
bad("WAV_OUTPUT_CAP_HIGH",base,4,cap=262145)
# Actual native target exact sample and metadata checks, both outer guards,
# preserve reserved media status +24, no writes to scratch.
src=['''Define wav check with label as text and actual as whole number and expected as whole number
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
for name,data,n,cap,status,meta,pcm,const in vec:
    src.append(f'    # {name}')
    i=0
    while i<len(data):
        if i+8<=len(data):
            word=data[i:i+8];v=int.from_bytes(word,"little",signed=True);j=i+8
            while j+8<=len(data) and data[j:j+8]==word:j+=8
            if j-i>=32:
                src.append(f'    Set p to {i}\n    While p is below {j}\n        Run mem write u64 with (src plus p),{v}\n        Increase p by 8\n    End while')
            else:
                for k in range(i,j,8):src.append(f'    Run mem write u64 with (src plus {k}),{v}')
            i=j
        else:
            src.append(f'    Run mem write u8 with (src plus {i}),{data[i]}');i+=1
    for off in [0,8,16,32,40,48,56,64]:src.append(f'    Run mem write u64 with (meta plus {off}),123')
    src.append('    Run mem write u64 with (meta plus 24),99')
    src.append('    Run mem write u64 with (meta plus 72),12345')
    src.append('    Run mem write u32 with (dst minus 4),3735928559')
    guard=min(cap,262144) if status!=1 else len(pcm)*2
    src.append(f'    Run mem write u8 with (dst plus {guard}),165')
    src.append('    Run mem write u32 with work,3735928559')
    src.append('    Run mem write u32 with table,3735928559')
    src.append(f'    Set rc to result of media decode extended with (src,{n},dst,{cap},table,meta,5,work)')
    src.append('    Set ok to 1')
    cond=' or '.join([f'result of mem read u64 with (meta plus {off}) is not {v}' for off,v in zip([0,8,16,32,40,48,56,64],meta)])
    src.append(f'    If rc is not {status} or {cond}\n        Set ok to 0\n    End if')
    if const:
        assert len(set(pcm))==1
        src.append(f'    Set p to 0\n    While p is below {len(pcm)}\n        If result of mem read u16 with (dst plus p multiplied by 2) is not {pcm[0]&65535}\n            Set ok to 0\n        End if\n        Increase p by 1\n    End while')
    else:
        for i,v in enumerate(pcm):
            src.append(f'    If result of mem read u16 with (dst plus {i*2}) is not {v&65535}\n        Set ok to 0\n    End if')
    src.append(f'    If result of mem read u32 with (dst minus 4) is not 3735928559 or result of mem read u8 with (dst plus {guard}) is not 165 or result of mem read u32 with (work) is not 3735928559 or result of mem read u32 with (table) is not 3735928559 or result of mem read u64 with (meta plus 24) is not 99 or result of mem read u64 with (meta plus 72) is not 12345\n        Set ok to 0\n    End if')
    src.append(f'    Run wav check with "{name}",ok,1')
    src.append('    If ok is 0\n        Run uart puts with " rc="\n        Run uart put dec with rc\n        Run uart putln with ""\n    End if')
src.append('    Run uart putln with "WAV_VECTOR_DONE"\nEnd definition\n')
(P/'wav_vectors.flow').write_text("\n".join(src));(P/'expected-count.txt').write_text(str(len(vec))+'\n')
print("WAV vectors",len(vec))
