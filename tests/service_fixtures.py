#!/usr/bin/env python3
"""Independent model-generated TCP, DNS and service protocol fixtures for native QEMU."""
import os, struct, sys, subprocess, selectors, time
from pathlib import Path

MAC=bytes.fromhex("020102030405")
HOP=bytes.fromhex("0200aabbccdd")
LOCAL=0xC0A80165; REMOTE=0x5DB8D822
LP=49152; RP=80; ISS=0xFFFFFFFE; RSS=0xFFFFFFFC
NOW=1000000
def csum(b):
    if len(b)%2: b+=b"\0"
    n=sum(struct.unpack("!"+"H"*(len(b)//2),b))
    while n>65535: n=(n&65535)+(n>>16)
    return (~n)&65535

def tcp(seq, ack, flags, body=b"", opts=b"", win=4096, bad=False, remote=REMOTE, dport=LP):
    hdr=struct.pack("!HHIIBBHHH",RP,dport,seq&0xffffffff,ack&0xffffffff,(20+len(opts))//4<<4,flags,win,0,0)+opts
    raw=hdr+body
    check=csum(struct.pack("!IIBBH",remote,LOCAL,0,6,len(raw))+raw)
    if bad: check^=1
    raw=raw[:16]+struct.pack("!H",check)+raw[18:]
    ip=struct.pack("!BBHHHBBHII",0x45,0,20+len(raw),1,0x4000,64,6,0,remote,LOCAL)
    ip=ip[:10]+struct.pack("!H",csum(ip))+ip[12:]
    return MAC+HOP+b"\x08\x00"+ip+raw

def out_tcp(seq,ack,flags,n=b"",mss=False,ident=0,win=8192):
    opts=b"\x02\x04\x01\xb8" if mss else b""
    hdr=struct.pack("!HHIIBBHHH",LP,RP,seq&0xffffffff,ack&0xffffffff,(20+len(opts))//4<<4,flags,win,0,0)+opts
    raw=hdr+n
    check=csum(struct.pack("!IIBBH",LOCAL,REMOTE,0,6,len(raw))+raw)
    raw=raw[:16]+struct.pack("!H",check)+raw[18:]
    ip=struct.pack("!BBHHHBBHII",0x45,0,20+len(raw),ident,0x4000,64,6,0,LOCAL,REMOTE)
    ip=ip[:10]+struct.pack("!H",csum(ip))+ip[12:]
    return HOP+MAC+b"\x08\x00"+ip+raw

def render():
    lines=[]; expects={}
    def add(s):lines.append("    "+s)
    def check(mark, expr, expect):
        add(f'Run uart puts with "{mark}="')
        add(f'Run uart put dec with ({expr})')
        add('Run uart putln with ""')
        expects[mark]=str(expect)
    def check_hex(mark, ptr, n_expr, expected):
        add(f'Run uart puts with "{mark}="')
        add(f'Run net fixture octets with ({ptr}), ({n_expr})')
        add('Run uart putln with ""')
        expects[mark]=expected.hex().upper()
    def data(ptr, b):
        for i,x in enumerate(b): add(f'Run mem write u8 with ({ptr} plus {i}), {x}')
    def read(pkt, label, expected=1, now=NOW+10000):
        data("frame",pkt)
        check(label,f"result of net tcp receive with (st, frame, {len(pkt)}, meta, {now})",expected)
    def send(mark,now,expected):
        add(f"Set size to result of net tcp output frame with (st, {now}, out, 512, mac, hop)")
        check(f"{mark}_LEN","size",len(expected))
        if expected: check_hex(mark,"out","size",expected)
    add("Run pi uart0 init")
    for name,off in [("st",0),("frame",12288),("out",16384),("meta",17408),("mac",17664),("hop",17680),("payload",17700),("resultbuf",18176)]:
        add(f"Set {name} to result of bss addr plus {off}")
    data("mac",MAC);data("hop",HOP)
    check("INIT",f"result of net tcp init with (st, {LOCAL}, {REMOTE}, {LP}, {RP}, {ISS}, {NOW})",1)
    send("SYN",NOW,out_tcp(ISS,0,2,mss=True,ident=65534))
    send("EARLY",NOW+500000,b"")
    send("RETRY",NOW+1000000,out_tcp(ISS,0,2,mss=True,ident=65535))
    read(tcp(RSS,0,18),"WRONG_ACK",0)
    read(tcp(RSS,ISS+1,18,bad=True),"BAD_CHECKSUM",0)
    read(tcp(RSS,ISS+1,18,opts=b"\x02\x04\x01\x90"),"SYN_ACK")
    check("ESTABLISHED","result of net tcp state with (st)",2)
    check("PEER_MSS","result of mem read u64 with (st plus 120)",400)
    send("HANDSHAKE_ACK",NOW+10000,out_tcp(ISS+1,RSS+1,16,ident=0))
    data("payload",b"abc")
    check("QUEUE","result of net tcp queue data with (st, payload, 3)",1)
    check("BUSY_QUEUE","result of net tcp queue data with (st, payload, 1)",0)
    send("DATA",NOW+20000,out_tcp(ISS+1,RSS+1,24,b"abc",ident=1))
    # ACK first byte, even across sequence wrap. Send remaining bytes once timeout arrives.
    read(tcp(RSS+1,ISS+2,16),"PARTIAL_ACK",now=NOW+30000)
    check("PARTIAL_LEN","result of mem read u64 with (st plus 72)",2)
    send("PARTIAL_RETRY",NOW+1030000,out_tcp(ISS+2,RSS+1,24,b"bc",ident=2))
    read(tcp(RSS+1,ISS+4,16),"FULL_ACK")
    check("TCP_SEND_IDLE","result of net tcp can send with (st)",400)
    read(tcp(RSS+2,ISS+4,24,b"BAD"),"OUT_OF_ORDER")
    check("DROP_OUT_OF_ORDER","result of mem read u64 with (st plus 104)",0)
    send("DUP_ACK",NOW+40000,out_tcp(ISS+4,RSS+1,16,ident=3))
    read(tcp(RSS+1,ISS+4,24,b"hello"),"DATA_RX")
    check("RX_COUNT","result of mem read u64 with (st plus 104)",5)
    check_hex("RX_BYTES","st plus 1024","5",b"hello")
    # Duplicate payload and no double-copy.
    read(tcp(RSS+1,ISS+4,24,b"hello"),"DUPLICATE")
    check("RX_DUP_COUNT","result of mem read u64 with (st plus 104)",5)
    send("ACK_RX",NOW+50000,out_tcp(ISS+4,RSS+6,16,ident=4,win=8187))
    check("TAKE","result of net tcp take with (st, resultbuf, 2)",2)
    check_hex("TAKEN","resultbuf","2",b"he")
    check_hex("REMAINING","st plus 1024","3",b"llo")
    read(tcp(RSS+6,ISS+4,17,b"!"),"FIN_WITH_DATA")
    check("CLOSE_WAIT","result of net tcp state with (st)",6)
    check_hex("FIN_REMAINING","st plus 1024","4",b"llo!")
    check("QUEUE_FIN","result of net tcp queue fin with (st)",1)
    send("FIN_ACK",NOW+60000,out_tcp(ISS+4,RSS+8,17,ident=5,win=8188))
    read(tcp(RSS+8,ISS+5,16),"LAST_ACK")
    check("DONE","result of net tcp state with (st)",9)
    # Retry limit and exact sequence RST.
    check("INIT2",f"result of net tcp init with (st, {LOCAL}, {REMOTE}, {LP}, {RP}, 5, {NOW})",1)
    for i,t in enumerate((1000000,2000000,4000000,8000000,16000000)):
        send(f"RETRY_LIMIT_{i}",t,out_tcp(5,0,2,mss=True,ident=5+i))
    send("RETRY_EXHAUSTED",24000000,b"")
    check("TIMEOUT_FAILED","result of net tcp state with (st)",10)
    check("TIMEOUT_ERROR","result of mem read u64 with (st plus 136)",1)
    check("INIT3",f"result of net tcp init with (st, {LOCAL}, {REMOTE}, {LP}, {RP}, 5, {NOW})",1)
    read(tcp(10,6,18),"SYN_ACK3")
    read(tcp(12,6,20),"SPOOF_RESET",0)
    read(tcp(11,6,20),"VALID_RESET")
    check("RESET_FAILED","result of net tcp state with (st)",10)
    check("RESET_ERROR","result of mem read u64 with (st plus 136)",2)
    # DNS: current owner CNAME chain, compressed pointers, case-insensitive
    # question, strict tuples, invalid pointer, wrong ID, TC and unrelated A.
    def qname(name):
        return b"".join(bytes([len(x)])+x.encode() for x in name.split("."))+b"\0"
    question=qname("example.com")+struct.pack("!HH",1,1)
    query=struct.pack("!HHHHHH",1337,0x0100,1,0,0,0)+question
    data("payload",query)
    def dns_rr(owner,typ,rd):
        return owner+struct.pack("!HHIH",typ,1,60,len(rd))+rd
    def dns_reply(answers, flags=0x8180,q=question,ident=1337):
        return struct.pack("!HHHHHH",ident,flags,1,len(answers),0,0)+q+b"".join(answers)
    pointer=b"\xc0\x0c"
    rr=dns_rr(pointer,1,struct.pack("!I",REMOTE))
    def dnsvector(mark, response, value):
        data("frame",response)
        check(mark,f"result of net dns validated address with (frame, {len(response)}, payload, {len(query)}, (meta plus 4096))",value)
    dnsvector("DNS_DIRECT",dns_reply([rr]),REMOTE)
    dnsvector("DNS_CASE_INSENSITIVE",dns_reply([rr],q=qname("EXAMPLE.COM")+struct.pack("!HH",1,1)),REMOTE)
    dnsvector("DNS_WRONG_ID",dns_reply([rr],ident=1338),0)
    dnsvector("DNS_TRUNCATED_FLAG",dns_reply([rr],flags=0x8380),0)
    dnsvector("DNS_ONLY_UNRELATED",dns_reply([dns_rr(qname("evil.com"),1,struct.pack("!I",REMOTE))]),0)
    dnsvector("DNS_TRUNCATED_RDATA",dns_reply([rr])[:-1],0)
    dnsvector("DNS_BAD_POINTER",dns_reply([dns_rr(b"\xc0\xff",1,struct.pack("!I",REMOTE))]),0)
    dnsvector("DNS_BROADCAST",dns_reply([dns_rr(pointer,1,struct.pack("!I",0xffffffff))]),0)
    alias=qname("alias.example.com")
    cname=dns_rr(pointer,5,alias)
    alias_offset=12+len(question)+2+10
    aliasptr=struct.pack("!H",0xC000|alias_offset)
    dnsvector("DNS_CNAME_CHAIN",dns_reply([cname,dns_rr(aliasptr,1,struct.pack("!I",REMOTE))]),REMOTE)
    dnsvector("DNS_CNAME_UNRELATED",dns_reply([cname,rr]),0)
    dnsvector("DNS_CNAME_LOOP",dns_reply([cname,dns_rr(aliasptr,5,pointer)]),0)
    dnsvector("DNS_CNAME_OWNER_POISON",dns_reply([cname,dns_rr(qname("evil.com"),1,struct.pack("!I",REMOTE))]),0)
    dnsvector("DNS_CNAME_FIRST_VALID",dns_reply([dns_rr(qname("evil.com"),1,struct.pack("!I",0x01020304)),cname,dns_rr(qname("alias.example.com"),1,struct.pack("!I",REMOTE))]),REMOTE)
    data("payload",b"example.com")
    check("HOST_QUERY_LEN","result of net dns host query with (resultbuf, 256, payload, 11, 1337)",len(query))
    check_hex("HOST_QUERY","resultbuf",str(len(query)),query)
    data("payload",b"-evil.com")
    check("HOST_REJECT_HYPHEN","result of net dns host query with (resultbuf, 256, payload, 9, 1337)",0)
    data("payload",b"a..com")
    check("HOST_REJECT_EMPTY_LABEL","result of net dns host query with (resultbuf, 256, payload, 6, 1337)",0)
    # ARP server: a request for device IP, exact reply and foreign request.
    peer=0xc0a80101
    request=b"\xff"*6+HOP+b"\x08\x06"+struct.pack("!HHBBH",1,2048,6,4,1)+HOP+struct.pack("!I",peer)+b"\0"*6+struct.pack("!I",LOCAL)
    data("frame",request)
    reply=HOP+MAC+b"\x08\x06"+struct.pack("!HHBBH",1,2048,6,4,2)+MAC+struct.pack("!I",LOCAL)+HOP+struct.pack("!I",peer)
    reply+=b"\0"*(60-len(reply))
    check("ARP_ANSWER_LEN",f"result of net arp response frame with (out,512,frame,{len(request)},mac,{LOCAL})",60)
    check_hex("ARP_ANSWER","out","60",reply)
    data("frame",request[:-4]+struct.pack("!I",LOCAL+1))
    check("ARP_FOREIGN_TARGET",f"result of net arp response frame with (out,512,frame,{len(request)},mac,{LOCAL})",0)
    # HTTP response framing, never trust partial content or chunked transfer.
    def httpvec(mark,response,code):
        data("frame",response)
        check(mark,f"result of net http response with (frame,{len(response)},meta)",code)
    response=b"HTTP/1.0 200 OK\r\nContent-Length: 5\r\n\r\nhello"
    httpvec("HTTP_COMPLETE",response,200)
    check("HTTP_BODY_OFFSET","result of mem read u64 with (meta)",len(response)-5)
    check("HTTP_BODY_LENGTH","result of mem read u64 with (meta plus 8)",5)
    httpvec("HTTP_SHORT_BODY",response[:-1],0)
    httpvec("HTTP_DUPLICATE_LENGTH",b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nContent-Length: 4\r\n\r\nhello",0)
    httpvec("HTTP_CLOSE_DELIMITED",b"HTTP/1.0 403 Forbidden\r\nServer: synthetic\r\n\r\nhello",403)
    httpvec("HTTP_CHUNKED_UNSUPPORTED",b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n",0)
    httpvec("HTTP_BAD_STATUS",b"HTTP/1.0 XYZ ERROR\r\n\r\nhello",0)
    httpvec("HTTP_NO_HEADERS_END",b"HTTP/1.0 200 OK\r\nContent-Length: 5\r\nhello",0)
    httpvec("HTTP_REDIRECT_NOT_FOLLOWED",b"HTTP/1.0 301 Moved\r\nLocation: https://example.com\r\n\r\n",301)
    req=b"GET / HTTP/1.0\r\nHost: example.com\r\nConnection: close\r\nUser-Agent: FlowOS-Astral/1.0\r\n\r\n"
    check("PUBLIC_HTTP_REQ_LENGTH","result of net public http request with (resultbuf)",len(req))
    check_hex("PUBLIC_HTTP_REQ","resultbuf",str(len(req)),req)
    # Service initialization, deadline validity, cancel semantics, and start
    # eligibility are called with synthetic lease state: no physical I/O.
    add("Set wptr to result of bss addr plus 4194304")
    add("Set wifi to result of bss addr plus 32768")
    add("Run net clear bytes with wifi, 160")
    add("Run mem write u64 with (wifi plus 56), 3")
    add(f"Run mem write u64 with (wifi plus 96), {LOCAL}")
    add(f"Run mem write u64 with (wptr plus 874112), {LOCAL}")
    add("Run mem write u64 with (wptr plus 874128), 4294967040")
    add("Run mem write u64 with (wptr plus 874136), 3232235777")
    add("Run mem write u64 with (wptr plus 874144), 134744072")
    add("Run mem write u64 with (wptr plus 874152), 3600")
    # Seed the real private DHCP scheduler with an independent synthetic
    # lease. No radio I/O: tests exercise actual production dispatcher.
    add("Run mem write u64 with (wifi plus 104), 6")
    add("Set recover st to 62914560")
    add("Set fixture lease to 62918656")
    add("Run wifi recovery attach with wptr, recover st")
    add("Run net clear bytes with fixture lease, 64")
    add(f"Run mem write u64 with fixture lease, {LOCAL}")
    add("Run mem write u64 with (fixture lease plus 8), 3232235777")
    add("Run mem write u64 with (fixture lease plus 16), 4294967040")
    add("Run mem write u64 with (fixture lease plus 24), 3232235777")
    add("Run mem write u64 with (fixture lease plus 32), 134744072")
    add("Run mem write u64 with (fixture lease plus 40), 3600")
    data("wptr plus 873472",MAC)
    check("SERVICE_RECOVERY_LEASE","result of recovery adopt with (recover st,fixture lease,wptr plus 873472,0,0,1)",1)
    add("Run wifi recovery commit with wifi,wptr,recover st,0")
    add("Run brcm services init with wifi, wptr")
    check("SERVICE_IDLE","result of brcm services status with (wptr)",0)
    check("LEASE_EXPIRY",f"result of brcm services lease expiry with ({LOCAL},{LOCAL},3600,100)",3600000100)
    check("LEASE_WRONG_ADDRESS",f"result of brcm services lease expiry with ({LOCAL},{LOCAL+1},3600,100)",0)
    check("HTTP_START","result of brcm services http start with (wifi,wptr)",1)
    check("HTTP_ARP_PHASE","result of brcm services status with (wptr)",1)
    check("HTTP_BUSY","result of brcm services http start with (wifi,wptr)",0)
    add("Run brcm services cancel with wptr")
    check("HTTP_CANCELLED","result of brcm services status with (wptr)",7)
    add("Run mem write u64 with (wifi plus 56), 1")
    check("HTTP_OFFLINE","result of brcm services http start with (wifi,wptr)",0)
    check("HTTP_OFFLINE_ERROR","result of brcm services error with (wptr)",1)
    # Full application path, with fake inbound Ethernet frames passed through
    # real BCDC pack/dispatch. The same output preparation produces packets;
    # test harness sends none of them to hardware.
    add("Run mem write u64 with (wifi plus 56), 3")
    add(f"Run mem write u64 with (wifi plus 96), {LOCAL}")
    add("Run brcm services init with wifi,wptr")
    add("Set svc to result of brcm services base with (wptr)")
    data("wptr plus 873472",MAC)
    check("APP_START","result of brcm services http start with (wifi,wptr)",1)
    add("Run mem write u64 with (svc plus 88), 1337")
    add("Run mem write u64 with (svc plus 96), 49152")
    add(f"Run mem write u64 with (svc plus 104), {len(query)}")
    data("svc plus 12800",query)
    def svc_out(mark, now, expected_len=-1):
        add(f"Set size to result of brcm services output frame with (wifi, wptr, svc, {now})")
        if expected_len >= 0:check(mark,"size",expected_len)
    def svc_rx(mark,pkt,now=NOW):
        data("frame",pkt)
        add(f"Set packed to result of brcm ethernet pack with ((wptr plus 860160), 4096, 1, frame, {len(pkt)})")
        check(mark,f"result of brcm services dispatch with (wifi,wptr,svc,packed,{now})",0)
    svc_out("APP_ARP_FRAME",NOW,60)
    svc_out("APP_ARP_NOT_DUE",NOW+5000,0)
    arp=MAC+HOP+b"\x08\x06"+struct.pack("!HHBBH",1,2048,6,4,2)+HOP+struct.pack("!I",peer)+MAC+struct.pack("!I",LOCAL)
    svc_rx("APP_ARP_RX",arp)
    check("APP_DNS_PHASE","result of brcm services status with (wptr)",2)
    svc_out("APP_DNS_FRAME",NOW+1000,42+len(query))
    dnsresp=dns_reply([rr])
    dnssrc=0x08080808
    udp=struct.pack("!HHHH",53,LP,8+len(dnsresp),0)+dnsresp
    uc=csum(struct.pack("!IIBBH",dnssrc,LOCAL,0,17,len(udp))+udp)
    udp=udp[:6]+struct.pack("!H",uc or 65535)+udp[8:]
    ip=struct.pack("!BBHHHBBHII",0x45,0,20+len(udp),3,0x4000,64,17,0,dnssrc,LOCAL)
    ip=ip[:10]+struct.pack("!H",csum(ip))+ip[12:]
    svc_rx("APP_DNS_RX",MAC+HOP+b"\x08\x00"+ip+udp)
    check("APP_TCP_PHASE","result of brcm services status with (wptr)",4)
    check("APP_REMOTE_IP","result of mem read u64 with (svc plus 72)",REMOTE)
    check("APP_TCP_STATE","result of net tcp state with (svc plus 512)",1)
    # Choose deterministic ISS for model expectation; peer limits MSS to 42.
    check("APP_INIT_TEST_ISS",f"result of net tcp init with ((svc plus 512),{LOCAL},{REMOTE},{LP},{RP},{ISS},{NOW})",1)
    svc_out("APP_SYN",NOW+2000,58)
    svc_rx("APP_SYNACK",tcp(RSS,ISS+1,18,opts=b"\x02\x04\x00\x2a"))
    svc_out("APP_GET_PART_1",NOW+3000,54+42)
    check_hex("APP_GET_1","svc plus 12288 plus 54","42",req[:42])
    svc_rx("APP_GET_ACK_1",tcp(RSS+1,ISS+1+42,16))
    svc_out("APP_GET_PART_2",NOW+4000,54+42)
    check_hex("APP_GET_2","svc plus 12288 plus 54","42",req[42:84])
    svc_rx("APP_GET_ACK_2",tcp(RSS+1,ISS+1+84,16))
    svc_out("APP_GET_PART_3",NOW+5000,54+len(req)-84)
    check_hex("APP_GET_3","svc plus 12288 plus 54",str(len(req)-84),req[84:])
    recvack=ISS+1+len(req)
    svc_rx("APP_GET_ACK_3",tcp(RSS+1,recvack,16))
    response=b"HTTP/1.0 200 OK\r\nContent-Length: 5\r\n\r\nhello"
    svc_rx("APP_DATA_OUT_OF_ORDER",tcp(RSS+1+20,recvack,24,response[20:]))
    check("APP_OOO_COUNT","result of brcm services http count with (wptr)",0)
    svc_rx("APP_DATA_1",tcp(RSS+1,recvack,24,response[:20]))
    svc_out("APP_DATA_ACK",NOW+6000,54)
    svc_rx("APP_DATA_2_FIN",tcp(RSS+1+20,recvack,25,response[20:]))
    check("APP_COMPLETE_BYTES","result of brcm services http count with (wptr)",len(response))
    check_hex("APP_HTTP_DATA","svc plus 1536",str(len(response)),response)
    svc_out("APP_LOCAL_FIN",NOW+7000,54)
    check("APP_CODE","result of brcm services http code with (wptr)",200)
    svc_rx("APP_LAST_ACK",tcp(RSS+1+len(response)+1,recvack+1,16))
    svc_out("APP_COMPLETED","1008000",0)
    check("APP_STATUS_COMPLETE","result of brcm services status with (wptr)",5)
    # A valid deauthentication event invalidates the displayed lease and probe.
    hdr=bytearray(72);hdr[12:14]=b"\x88\x6c";hdr[14:24]=bytes.fromhex("80010000000010180001")
    struct.pack_into("!H",hdr,24,2)
    struct.pack_into("!I",hdr,28,6)
    struct.pack_into("!I",hdr,32,0)
    bcsize=len(hdr)+16
    event=struct.pack("<HHBBBBBBBB",bcsize,(~bcsize)&65535,0,1,0,12,0,0,0,0)+bytes([32,0,0,0])+hdr
    data("frame",event)
    add(f"Run brcm services link event with wifi,frame,{len(event)}")
    check("APP_DEAUTH_LINK","result of mem read u64 with (wifi plus 56)",1)
    check("APP_DEAUTH_ADDR","result of mem read u64 with (wifi plus 96)",0)
    add('Run uart putln with "SERVICE_VECTOR_DONE"')
    add("While 1 is 1")
    add("    Run cpu pause")
    add("End while")
    preamble="""Define net fixture octets with ptr as whole number and n as whole number
    Set i to 0
    While i is below n
        Set value to result of mem read u8 with (ptr plus i)
        Set hi to result of bshr with (value, 4)
        Set lo to result of band with (value, 15)
        If hi is greater than 9
            Run uart putc with (hi plus 55)
        Otherwise
            Run uart putc with (hi plus 48)
        End if
        If lo is greater than 9
            Run uart putc with (lo plus 55)
        Otherwise
            Run uart putc with (lo plus 48)
        End if
        Increase i by 1
    End while
End definition

Define kernel main
"""
    return preamble+"\n".join(lines)+"\nEnd definition\n",expects

def main():
    source,expect=render()
    base=Path("build/pi4")
    if "--run" not in sys.argv:
        (base/"service-vector.flow").write_text(source); return
    qemu=os.environ.get("QEMU_PI4","qemu-system-aarch64")
    cmd=[qemu,"-M","raspi4b","-kernel",str(base/"service-vector.img"),"-display","none","-serial","stdio","-monitor","none"]
    p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    log=b""
    try:
        with selectors.DefaultSelector() as s:
            s.register(p.stdout,selectors.EVENT_READ); deadline=time.monotonic()+120
            while time.monotonic()<deadline:
                if p.poll() is not None: log+=p.stdout.read(); break
                for key,_ in s.select(0.5):
                    d=os.read(key.fileobj.fileno(),4096)
                    if d:log+=d
                if b"SERVICE_VECTOR_DONE" in log:break
    finally:
        p.terminate()
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill();p.wait()
    (base/"service-vector.log").write_bytes(log)
    text=log.decode("ascii",errors="replace")
    print(text)
    vals=dict(line.split("=",1) for line in text.splitlines() if "=" in line)
    failures=[f"{key}: expected {val}, got {vals.get(key)}" for key,val in expect.items() if vals.get(key)!=val]
    if "SERVICE_VECTOR_DONE" not in text:failures.append("missing end marker")
    if failures:raise SystemExit("\n".join(failures))
    print(f"PASS: {len(expect)} native service assertions")

if __name__=="__main__": main()
