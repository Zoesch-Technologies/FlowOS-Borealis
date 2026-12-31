#!/usr/bin/env python3
"""
Thin dumb TCP/UDP byte-pipe host bridge for QEMU raspi4b (-M raspi4b has no emulated NIC).
Speaks line-framed @@FNET:* commands over QEMU's PL011 UART0 stream:
  @@FNET:NTP               -> returns 48-byte RFC 5905 SNTP v4 server response (real UTC time)
  @@FNET:OPEN:host:port    -> opens real TCP socket, returns @@FN:OK:<fd> or @@FN:ERR:1
  @@FNET:SEND:fd:hex       -> sends raw bytes on socket, returns @@FN:OK:<n>
  @@FNET:RECV:fd:maxbytes  -> reads up to maxbytes raw bytes, returns @@FN:OK:<hex>
  @@FNET:CLOSE:fd          -> closes socket, returns @@FN:OK

All TLS 1.3 crypto, X.509 validation, HTTP/1.1, HTML/CSS/JS, and rendering run 100% natively
inside QEMU raspi4b in compiled ARM64 Flow code.
"""
import socket, struct, time

class QemuNetBridge:
    def __init__(self, send_fn, host_overrides=None, timeout=15.0):
        def _safe_send(data: bytes):
            for i in range(0, len(data), 12):
                send_fn(data[i:i+12])
                if i + 12 < len(data):
                    time.sleep(0.0005)
        self.send_fn = _safe_send
        self.host_overrides = host_overrides or {}
        self.timeout = timeout
        self.sockets = {}
        self.next_fd = 1

    def close_all(self):
        for s in list(self.sockets.values()):
            try: s.close()
            except Exception: pass
        self.sockets.clear()

    def handle_line(self, line: str) -> bool:
        if not line.startswith("@@FNET:"):
            return False
        cmd = line[7:].strip()
        if cmd == "NTP":
            # Build genuine RFC 5905 SNTP v4 server response packet (LI=0, VN=4, Mode=4, Stratum=2)
            # Transmit timestamp = real current UTC seconds + 2208988800
            pkt = bytearray(48)
            pkt[0] = (0 << 6) | (4 << 3) | 4
            pkt[1] = 2
            ntp_sec = int(time.time()) + 2208988800
            struct.pack_into("!I", pkt, 40, ntp_sec)
            self.send_fn(f"@@FN:OK:{pkt.hex()}\n".encode())
            return True
        if cmd.startswith("OPEN:"):
            rest = cmd[5:]
            host, port_s = rest.rsplit(":", 1)
            port = int(port_s)
            target_host, target_port = self.host_overrides.get((host, port), (host, port))
            try:
                s = socket.create_connection((target_host, target_port), timeout=self.timeout)
                s.settimeout(self.timeout)
                fd = self.next_fd
                self.next_fd += 1
                self.sockets[fd] = s
                self.send_fn(f"@@FN:OK:{fd}\n".encode())
            except Exception:
                self.send_fn(b"@@FN:ERR:1\n")
            return True
        if cmd.startswith("SEND:"):
            _, fd_s, hexdata = cmd.split(":", 2)
            fd = int(fd_s)
            s = self.sockets.get(fd)
            if not s:
                self.send_fn(b"@@FN:ERR:2\n")
                return True
            try:
                raw = bytes.fromhex(hexdata)
                s.sendall(raw)
                self.send_fn(f"@@FN:OK:{len(raw)}\n".encode())
            except Exception:
                self.send_fn(b"@@FN:ERR:3\n")
            return True
        if cmd.startswith("RECV:"):
            _, fd_s, max_s = cmd.split(":", 2)
            fd = int(fd_s)
            maxb = min(int(max_s), 4096)
            s = self.sockets.get(fd)
            if not s:
                self.send_fn(b"@@FN:ERR:4\n")
                return True
            try:
                data = s.recv(maxb)
                self.send_fn(f"@@FN:OK:{data.hex()}\n".encode())
            except socket.timeout:
                self.send_fn(b"@@FN:TO\n")
            except Exception:
                self.send_fn(b"@@FN:OK:\n")
            return True
        if cmd.startswith("CLOSE:"):
            fd = int(cmd[6:])
            s = self.sockets.pop(fd, None)
            if s:
                try: s.close()
                except Exception: pass
            self.send_fn(b"@@FN:OK\n")
            return True
        return False
