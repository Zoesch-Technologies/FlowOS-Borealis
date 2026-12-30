#!/usr/bin/env python3
"""Independent synthetic protocol fixtures and native QEMU harness."""
import os, struct, sys, subprocess, selectors, time
from pathlib import Path

MAC = bytes.fromhex("020102030405")
XID = 0x12345678
IP = 0xC0A80165
SERVER = 0xC0A80101
DNS = 0x08080808
MASK = 0xFFFFFF00

def checksum(b):
    b += bytes(len(b) % 2)
    acc = sum(struct.unpack(f"!{len(b)//2}H", b))
    while acc >> 16:
        acc = (acc & 0xffff) + (acc >> 16)
    return (~acc) & 0xffff

def dhcp(msgtype, response=False):
    b = bytearray(300)
    struct.pack_into("!BBBBI", b, 0, 2 if response else 1, 1, 6, 0, XID)
    struct.pack_into("!H", b, 10, 0x8000)
    if response:
        struct.pack_into("!I", b, 16, IP)
    b[28:34] = MAC
    b[236:240] = bytes.fromhex("63825363")
    opts = bytes([53, 1, msgtype])
    if response:
        opts += b"".join(bytes([kind, 4]) + struct.pack("!I", val)
                         for kind, val in ((54, SERVER), (1, MASK), (3, SERVER), (6, DNS), (51, 3600)))
    else:
        opts += bytes([61, 7, 1]) + MAC
        if msgtype == 3:
            opts += bytes([50, 4]) + struct.pack("!I", IP)
            opts += bytes([54, 4]) + struct.pack("!I", SERVER)
        opts += bytes([55, 4, 1, 3, 6, 51])
    opts += b"\xff"
    b[240:240+len(opts)] = opts
    udp = struct.pack("!HHHH", 67 if response else 68, 68 if response else 67, 308, 0) + b
    hdr = bytearray(struct.pack("!BBHHHBBHII", 0x45, 0, 328, XID & 0xffff, 0, 64, 17, 0,
                                SERVER if response else 0, 0xffffffff))
    struct.pack_into("!H", hdr, 10, checksum(bytes(hdr)))
    return b"\xff"*6 + (b"\x02\x00\x00\x00\x00\x01" if response else MAC) + b"\x08\x00" + hdr + udp

def ioctl(replacement=False):
    # Valid reply, response to request ID 7, command 20, 4-byte value.
    flags = (7 << 16) | (1 if replacement else 0)
    return struct.pack("<HHBBBBBBBBIIII", 32, (~32)&65535, 0,0,0,12,0,0,0,0,20,4,flags,0)+b"\x01\x00\x00\x00"

def event(status=6, event_type=46):
    hdr = bytearray(72)
    hdr[12:14] = bytes.fromhex("886c")
    hdr[14:24] = bytes.fromhex("80010000000010180001")
    struct.pack_into("!H", hdr, 24, 2)   # event message version
    struct.pack_into("!I", hdr, 28, event_type)
    struct.pack_into("!I", hdr, 32, status)
    size = 16 + len(hdr)
    return struct.pack("<HHBBBBBBBB",size,(~size)&65535,0,1,0,12,0,0,0,0)+bytes([32,0,0,0])+hdr

HOP = bytes.fromhex("0200aabbccdd")
REMOTE = 0x5DB8D822
DNSID = 0x4A1B
PORT = 50123
SEQ = 0x12345678
RSEQ = 0xA1B2C3D4

def arp(reply=False):
    eth = (MAC+HOP if reply else b"\xff"*6+MAC)+b"\x08\x06"
    sender = HOP+struct.pack("!I",SERVER) if reply else MAC+struct.pack("!I",IP)
    target = MAC+struct.pack("!I",IP) if reply else bytes(6)+struct.pack("!I",SERVER)
    result=eth+struct.pack("!HHBBH",1,0x800,6,4,2 if reply else 1)+sender+target
    return result+bytes(60-len(result))

def dns_query():
    return struct.pack("!HHHHHH",DNSID,0x100,1,0,0,0)+b"\x07example\x03com\x00\x00\x01\x00\x01"

def dns_reply():
    q=dns_query()
    return struct.pack("!HHHHHH",DNSID,0x8180,1,1,0,0)+q[12:]+b"\xc0\x0c"+struct.pack("!HHIH",1,1,60,4)+struct.pack("!I",REMOTE)

def ipv4_packet(proto,payload,src,dst,ident,srcmac,dstmac):
    hdr=bytearray(struct.pack("!BBHHHBBHII",0x45,0,len(payload)+20,ident&65535,0x4000,64,proto,0,src,dst))
    struct.pack_into("!H",hdr,10,checksum(bytes(hdr)))
    return dstmac+srcmac+b"\x08\x00"+hdr+payload

def udp_packet(response=False):
    data=dns_reply() if response else dns_query()
    src,dst=(DNS,IP) if response else (IP,DNS)
    udp=bytearray(struct.pack("!HHHH",53 if response else PORT,PORT if response else 53,8+len(data),0)+data)
    cks=checksum(struct.pack("!IIBBH",src,dst,0,17,len(udp))+udp)
    struct.pack_into("!H",udp,6,cks or 65535)
    return ipv4_packet(17,udp,src,dst,DNSID,HOP if response else MAC,MAC if response else HOP)

def tcp_packet(response=False):
    src,dst=(REMOTE,IP) if response else (IP,REMOTE)
    seq,ack=(RSEQ,SEQ+1) if response else (SEQ,0)
    tcp=bytearray(struct.pack("!HHIIBBHHH",443 if response else PORT,PORT if response else 443,seq,ack,0x50,0x12 if response else 2,4096,0,0))
    struct.pack_into("!H",tcp,16,checksum(struct.pack("!IIBBH",src,dst,0,6,len(tcp))+tcp))
    return ipv4_packet(6,tcp,src,dst,seq,HOP if response else MAC,MAC if response else HOP)

def assign(ptr, data):
    return "".join(f"    Run mem write u8 with ({ptr} plus {i}), {v}\n" for i, v in enumerate(data))

def number(label, expression):
    return f'    Run uart puts with "{label}="\n    Run uart put dec with ({expression})\n    Run uart putln with ""\n'

def generate():
    text = """Define vector bytes with ptr as whole number and n as whole number
    Set i to 0
    While i is below n
        Set v to result of mem read u8 with (ptr plus i)
        Set hi to result of bshr with (v, 4)
        Set lo to result of band with (v, 15)
        If hi is below 10
            Run uart putc with (48 plus hi)
        Otherwise
            Run uart putc with (87 plus hi)
        End if
        If lo is below 10
            Run uart putc with (48 plus lo)
        Otherwise
            Run uart putc with (87 plus lo)
        End if
        Increase i by 1
    End while
    Run uart putln with ""
End definition
Define kernel main
    Run pi uart0 init
    Set buf to result of bss addr
    Set mac to buf plus 5120
    Set lease to buf plus 5200
    Set st to buf plus 5400
    Set src to buf plus 6000
"""
    text += assign("mac", MAC)
    for typ,name in ((1,"DISCOVER"),(3,"REQUEST")):
        text += f'    Set n to result of net dhcp build with (buf, 512, mac, {XID}, {typ}, {IP}, {SERVER})\n'
        text += f'    Run uart puts with "{name}="\n    Run vector bytes with buf, n\n'
    text += assign("buf", dhcp(2,True))
    text += number("OFFER", f"result of net dhcp parse with (buf, 342, mac, {XID}, lease)")
    text += number("FOREIGN", f"result of net dhcp parse with (buf, 342, mac, {XID+1}, lease)")
    text += number("TRUNCATED", f"result of net dhcp parse with (buf, 300, mac, {XID}, lease)")
    text += assign("buf",dhcp(5,True))
    text += number("ACK", f"result of net dhcp parse with (buf, 342, mac, {XID}, lease)")
    for name,off in (("ADDR",0),("SERVER",8),("MASK",16),("ROUTER",24),("DNS",32),("SECONDS",40)):
        text += number(name,f"result of mem read u64 with (lease plus {off})")
    text += "    Run mem write u8 with (buf plus 282), 53\n    Run mem write u8 with (buf plus 283), 200\n"
    text += number("BAD_OPTION", f"result of net dhcp parse with (buf, 342, mac, {XID}, lease)")
    text += assign("buf",ioctl())
    text += '    Run brcm iovar value with src, 8, 305419896\n    Run uart puts with "IOVAR_UNALIGNED="\n    Run vector bytes with (src plus 8), 5\n'
    text += number("CONTROL_OK","result of brcm control reply with (buf, 32, 7, 20)")
    text += number("WRONG_REQ_VALID","result of brcm control reply with (buf, 32, 8, 20) is at least 0")
    # use explicit branch since number() expects an integer not a condition
    text=text.replace('Run uart put dec with (result of brcm control reply with (buf, 32, 8, 20) is at least 0)','Run uart put dec with (0 minus result of brcm control reply with (buf, 32, 8, 20))')
    text += assign("buf",ioctl(True))
    text += number("CONTROL_ERROR","0 minus result of brcm control reply with (buf, 32, 7, 20)")
    text += "    Run mem write u8 with (buf plus 2), 0\n"
    text += number("CONTROL_MALFORMED","0 minus result of brcm control reply with (buf, 32, 7, 20)")
    text += assign("buf",event())
    text += "    Run mem write u64 with (st plus 56), 2\n"
    text += number("EVENT_AUTH","result of brcm event handle with (st, buf, 88)")
    text += number("AUTH_ONLY_STATE","result of mem read u64 with (st plus 56)")
    text += assign("buf",event(0,0))
    text += number("EVENT_ASSOC","result of brcm event handle with (st, buf, 88)")
    text += number("LINK_STATE","result of mem read u64 with (st plus 56)")
    text += assign("src",b"fixture")
    text += '    Set n to result of brcm extended join payload with (buf, src, 7)\n    Run uart puts with "JOIN_PAYLOAD="\n    Run vector bytes with buf, n\n'

    text += assign("buf",event(7))
    text += "    Run mem write u64 with (st plus 56), 2\n    Run mem write u64 with (result of bss addr plus 29176), 0\n"
    text += number("EVENT_TIMEOUT","result of brcm event handle with (st, buf, 88)")
    text += number("WAIT_STATE","result of mem read u64 with (st plus 56)")
    text += '    Set n to result of brcm named iovar payload with (buf, "bsscfg:sup_wpa", 1, 1)\n    Run uart puts with "BSS_SUP_WPA="\n    Run vector bytes with buf, n\n'
    text += assign("src",bytes(range(32)))
    text += '    Set n to result of brcm legacy pmk payload with (buf, src)\n    Run uart puts with "LEGACY_PMK="\n    Run vector bytes with buf, n\n'
    text += assign("src",MAC)
    text += number("VALID_BSSID","result of brcm valid bssid with (src)")
    text += assign("src",bytes(6))
    text += number("EMPTY_BSSID","result of brcm valid bssid with (src)")
    text += number("FRAME_INT", "result of brcm frame indicated with (64, 0, 0)")
    text += number("FRAME_BYTES", "result of brcm frame indicated with (0, 88, 0)")
    text += number("FRAME_DRAIN", "result of brcm frame indicated with (0, 0, 1)")
    text += number("FRAME_EMPTY", "result of brcm frame indicated with (128, 0, 0)")
    text += number("FRAME_ERROR", "result of brcm frame indicated with ((0 minus 1), 0, 1)")
    text += number("R5_OK","result of sdio r5 ok with (0)")
    text += number("R5_ERROR","result of sdio r5 ok with (512)")
    text += number("CMD52","result of sdio pack cmd52 arg with (1, 1, 65550, 8)")
    text += number("CMD53","result of sdio pack cmd53 arg with (0, 2, 0, 0, 32768, 64)")
    text += assign("src",HOP)
    text += f'    Set n to result of net arp build with (buf, 512, mac, {IP}, {SERVER})\n    Run uart puts with "ARP_REQ="\n    Run vector bytes with buf, n\n'
    text += assign("buf",arp(True))
    text += number("ARP_REPLY",f"result of net arp reply with (buf, 60, mac, {IP}, {SERVER}, (src plus 64))")
    text += '    Run uart puts with "ARP_MAC="\n    Run vector bytes with (src plus 64), 6\n'
    text += assign("src plus 128",b"example.com")
    text += f'    Set qlen to result of net dns query with ((src plus 256), 256, (src plus 128), 11, {DNSID})\n    Run uart puts with "DNS_QUERY="\n    Run vector bytes with (src plus 256), qlen\n'
    text += f'    Set n to result of net udp build with (buf, 512, mac, src, {IP}, {DNS}, {PORT}, 53, {DNSID}, (src plus 256), qlen)\n    Run uart puts with "DNS_UDP="\n    Run vector bytes with buf, n\n'
    udpr=udp_packet(True)
    text += assign("buf",udpr)
    text += number("DNS_ANSWER",f"result of net dns udp reply with (buf, {len(udpr)}, {DNS}, {IP}, {PORT}, (src plus 256), qlen)")
    text += "    Run mem write u8 with (buf plus 40), 1\n"
    text += number("DNS_BAD_CSUM",f"result of net dns udp reply with (buf, {len(udpr)}, {DNS}, {IP}, {PORT}, (src plus 256), qlen)")
    text += f'    Set n to result of net tcp probe packet with (buf, 512, mac, src, {IP}, {REMOTE}, {PORT}, 443, {SEQ}, 0, 2)\n    Run uart puts with "TCP_SYN="\n    Run vector bytes with buf, n\n'
    tcpr=tcp_packet(True)
    text += assign("buf",tcpr)
    text += number("TCP_REPLY",f"result of net tcp probe reply with (buf, {len(tcpr)}, {REMOTE}, {IP}, {PORT}, 443, {SEQ}, (src plus 64))")
    text += number("TCP_ACK_REMOTE","result of mem read u64 with (src plus 64)")
    text += number("TCP_WRONG_SEQ",f"result of net tcp probe reply with (buf, {len(tcpr)}, {REMOTE}, {IP}, {PORT}, 443, {SEQ+1}, (src plus 64))")
    text += number("CLOCK_100M","result of sdio clock divisor with (100000000, 400000)")
    text += number("CLOCK_250M","result of sdio clock divisor with (250000000, 400000)")
    text += number("CLOCK_BAD","result of sdio clock divisor with (100000000, 0)")
    erom = struct.pack("<IIIIIIIIIII", (0x83e<<8)|1, 1, 3, 0x18003005, 0x181030c5,
                      (0x829<<8)|1, 1, 3, 0x18004005, 0x181040c5, 15)
    text += assign("buf",erom)
    text += number("EROM_CR4","result of brcm erom core with (buf, 44, 2110, lease)")
    text += number("EROM_CR4_REG","result of mem read u64 with (lease)")
    text += number("EROM_CR4_WRAP","result of mem read u64 with (lease plus 8)")
    text += number("EROM_SDIO","result of brcm erom core with (buf, 44, 2089, lease)")
    text += number("EROM_SDIO_REG","result of mem read u64 with (lease)")
    text += number("EROM_TRUNC","result of brcm erom core with (buf, 16, 2110, lease)")
    text += assign("src",b"abc")
    text += '    Set n to result of brcm clm chunk with (buf, 512, src, 3, 6)\n    Run uart puts with "CLM_CHUNK="\n    Run vector bytes with buf, n\n'
    text += """    Run uart putln with "NETWORK_VECTORS_DONE"
    While 1 is 1
        Run cpu pause
    End while
End definition
"""
    Path("build/pi4/network-vector.flow").write_text(text)

def run():
    qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
    p = subprocess.Popen([qemu, "-M", "raspi4b", "-kernel", "build/pi4/network-vector.img",
        "-display", "none", "-serial", "stdio", "-monitor", "none"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    log=b""
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout,selectors.EVENT_READ); deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                if p.poll() is not None:
                    log+=p.stdout.read(); break
                for key,_ in sel.select(.5):
                    log+=os.read(key.fileobj.fileno(),4096)
                if b"NETWORK_VECTORS_DONE" in log: break
    finally:
        p.terminate()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill();p.wait()
        Path("build/qemu-network-vectors.log").write_bytes(log)
    results=dict(line.split("=",1) for line in log.decode(errors="replace").splitlines() if "=" in line)
    expected={"DISCOVER":dhcp(1).hex(),"REQUEST":dhcp(3).hex(),"OFFER":"2","FOREIGN":"0","TRUNCATED":"0","ACK":"5","ADDR":str(IP),"SERVER":str(SERVER),"MASK":str(MASK),"ROUTER":str(SERVER),"DNS":str(DNS),"SECONDS":"3600","BAD_OPTION":"0","CONTROL_OK":"4","WRONG_REQ_VALID":"2","CONTROL_ERROR":"3","CONTROL_MALFORMED":"1","EVENT_AUTH":"0","AUTH_ONLY_STATE":"2","EVENT_ASSOC":"1","LINK_STATE":"3","JOIN_PAYLOAD":(b"join\0"+struct.pack("<I",7)+b"fixture"+bytes(25)+b"\xff"+bytes(3)+b"\xff"*22+bytes(6)).hex(),"EVENT_TIMEOUT":"0","WAIT_STATE":"2","BSS_SUP_WPA":(b"bsscfg:sup_wpa\0"+bytes(4)+struct.pack("<I",1)).hex(),"LEGACY_PMK":(struct.pack("<HH",32,0)+bytes(range(32))+bytes(34)).hex(),"VALID_BSSID":"1","EMPTY_BSSID":"0","FRAME_INT":"1","FRAME_BYTES":"1","FRAME_DRAIN":"1","FRAME_EMPTY":"0","FRAME_ERROR":"0","R5_OK":"1","R5_ERROR":"0","CMD52":str((1<<31)|(1<<28)|(65550<<9)|8),"CMD53":str((2<<28)|(32768<<9)|64)}
    expected["IOVAR_UNALIGNED"]="0078563412"
    expected.update({"ARP_REQ":arp().hex(),"ARP_REPLY":"1","ARP_MAC":HOP.hex(),
        "DNS_QUERY":dns_query().hex(),"DNS_UDP":udp_packet().hex(),
        "DNS_ANSWER":str(REMOTE),"DNS_BAD_CSUM":"0","TCP_SYN":tcp_packet().hex(),
        "TCP_REPLY":"1","TCP_ACK_REMOTE":str(RSEQ+1),"TCP_WRONG_SEQ":"0"})
    expected.update({"EROM_CR4":"1","EROM_CR4_REG":str(0x18003000),"EROM_CR4_WRAP":str(0x18103000),
        "EROM_SDIO":"1","EROM_SDIO_REG":str(0x18004000),"EROM_TRUNC":"0",
        "CLM_CHUNK":(b"clmload\0"+struct.pack("<HHII",0x1006,2,3,0)+b"abc").hex(),"CLOCK_100M":str(125<<8),"CLOCK_250M":str((57<<8)|64),"CLOCK_BAD":"0"})
    for key,value in expected.items():
        actual=results.get(key)
        assert actual==value,(key,actual,value)
        print("PASS",key)
    assert "NETWORK_VECTORS_DONE" in log.decode()
    print(f"PASS {len(expected)} native network wire-format assertions; no radio or real network tested")

if __name__=="__main__":
    run() if "--run" in sys.argv else generate()
