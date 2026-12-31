#!/usr/bin/env python3
"""Document API, crash recovery, filesystem checks and booted FlowCode tests."""
from __future__ import annotations
import argparse, os, shutil, struct, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from borealis_doc_harness import *
from verify_borealis_storage import make_exfat_part, make_borealis_mbr_disk, read_exfat_tree, run_cmd

WORK = ROOT / "build/pi4/docio"
SHOTS = Path(os.environ.get("BOREALIS_DOCIO_SHOTS", str(ROOT / "artifacts/docio-screenshots"))).resolve()
B1 = 0x0C001000
B2 = 0x0C201000
L1 = 0x0C400000
L2 = L1 + 8
CAP = 131072
G = DOCIO

SPECIAL = b"Punctuation !@#$%^&*()_+-=[]{};',.<>/?|~\nSecond line\tTab\r\n"
OLD = b"# original\n" + bytes(65 + i % 26 for i in range(5000))
NEW = b"# replacement\n" + bytes(97 + i % 26 for i in range(9000))

def check(cond, label, detail=""):
    if not cond:
        print(f"FAIL {label} {detail}", flush=True)
        raise AssertionError(label)
    print(f"PASS {label}", flush=True)

def named(s):
    assert '"' not in s and chr(92) not in s
    return '"' + s + '"'

def program():
    helpers = f"""
Define dt loadbytes with addr as whole number and nbytes as whole number
    Run bblk copy with {B1}, addr, nbytes
    Run mem write u64 with {L1}, nbytes
End definition

Define dt putcontent with s as text
    Set n to result of fops put cstr with ({B1}, s)
    Run mem write u64 with {L1}, n
End definition

Define dt matches with addr as whole number and nbytes as whole number returning whole number
    If result of mem read u64 with ({L2}) is not nbytes
        Return 0
    End if
    Return result of bblk mem eq with ({B2}, addr, nbytes)
End definition

Define dt dyn write with overwrite as whole number returning whole number
    Return result of docio write file with (11, (result of mem read u64 with ({CTL+48})), {IN2}, (result of mem read u64 with ({CTL+40})), overwrite)
End definition

Define dt identity with value as whole number returning whole number
    Return value
End definition

Define dt dialog store with s as text
    Run docio storeas with 11, 1
    Set ign to result of docio key with (11, 1, 1)
    Set i to 1
    While i is at most length of s
        Set ign2 to result of docio key with (11, 1, (byte i of s))
        Increase i by 1
    End while
    Set ign3 to result of docio key with (11, 1, 13)
End definition
"""
    out = [INIT, helpers, "Define kernel main", "    Run pi uart0 init", "    Run dt reset",
           f"    Run docio bind with 11, {B1}, {CAP}, {L1}, \".txt\", \"Documents\"",
           f"    Run docio bind with 12, {B2}, {CAP}, {L2}, \".txt\", \"Documents\"",
           f"    Set ctl to {CTL}",
           "    Set mode to result of mem read u64 with (ctl)",
           f"    Run dt loadbytes with {IN1}, (result of mem read u64 with (ctl plus 32))",
           f"    Run mem write u8 with {B1-1}, 165",
           f"    Run mem write u8 with {B2-1}, 165",
           "    Set wp to result of bwm slot ptr with (1)"]

    def c(line): out.append("        " + line)
    def eq(expr, val, label): c(f'Run dt eq with (result of {expr}), {val}, "{label}"')
    def begin(n): out.append(f"    If mode is {n}")
    def end(): out.append("    End if")
    def rd(name, addr=IN1, count=None, folder=0, label=None):
        if count is None:
            count = f"(result of mem read u64 with ({CTL+32}))"
        eq(f"dt read with (12, {folder}, {named(name)})", 1, label or f"read {name}")
        eq(f"dt matches with ({addr}, {count})", 1, (label or f"read {name}") + " contents")
    def wr(name, val=1, overwrite=0, folder=0, label=None):
        eq(f"dt write with (11, {folder}, {named(name)}, {overwrite})", val, label or f"write {name}")

    begin(0)
    for off in [0, 1024, 16384, 61440, 126968]:
        c(f"Run mem write u64 with {G+off}, 12345")
    c(f"Run mem write u8 with {G-1}, 77")
    c(f"Run mem write u8 with {G+126976}, 78")
    c(f"Run bblk copy with {0x0C500000}, {G+1024+11*512}, 1024")
    c("Run docio init")
    c(f"""Set zsum to 0
        Set zi to 0
        While zi is below 126976
            If result of mem read u64 with ({G} plus zi) is not 0
                Increase zsum by 1
            End if
            Increase zi by 8
        End while""")
    c('Run dt eq with zsum, 0, "document region cleared at initialization"')
    eq(f"mem read u8 with ({G-1})", 77, "initialization preserves preceding byte")
    eq(f"mem read u8 with ({G+126976})", 78, "initialization preserves following byte")
    c(f"Run bblk copy with {G+1024+11*512}, {0x0C500000}, 1024")

    wr("roundtrip.txt", label="round-trip write")
    rd("roundtrip.txt", label="round-trip independent read")
    wr("roundtrip.txt", 0, label="write without overwrite rejects existing file")
    eq("docio last err", 9, "existing file error")
    rd("roundtrip.txt", label="rejected write preserves original")
    c("""Run dt putcontent with "short replacement" """.rstrip())
    wr("roundtrip.txt", overwrite=1, label="overwrite with shorter content")
    c(f"""Set en to result of fops put cstr with ({0x0C500000}, "short replacement")""")
    rd("roundtrip.txt", 0x0C500000, "en", label="shorter overwrite read")
    c(f"Run dt loadbytes with {IN1}, (result of mem read u64 with (ctl plus 32))")
    wr("roundtrip.txt", overwrite=1, label="overwrite with longer content")
    rd("roundtrip.txt", label="longer overwrite read")
    c(f"Run dt loadbytes with {IN1}, 0")
    wr("empty.txt", label="write empty file")
    rd("empty.txt", IN1, 0, label="read empty file")
    c(f"Run dt loadbytes with {IN1}, (result of mem read u64 with (ctl plus 32))")
    wr("root.txt", folder=1, label="write to My Files root")
    rd("root.txt", folder=1, label="read from My Files root")
    eq("""dt read with (12, 0, "missing.txt")""", 0, "missing file rejected")
    eq("docio last err", 10, "missing file error")
    eq(f"dt matches with ({IN1}, (result of mem read u64 with (ctl plus 32)))", 1, "failed read preserves buffer")

    c("Run mem write u64 with (wp plus 120), 1")
    c("""Run dt dialog store with "first" """.rstrip())
    eq(f"mem read u64 with ({G+8})", 0, "Save As creates named document")
    eq("mem read u64 with (wp plus 120)", 0, "successful Save As clears unsaved state")
    rd("first.txt", label="Save As adds default extension")
    c("""Run dt putcontent with "saved under another name" """.rstrip())
    c("""Run dt dialog store with "second" """.rstrip())
    rd("first.txt", label="Save As preserves previous file")
    c("""Run dt dialog store with "first" """.rstrip())
    eq(f"mem read u64 with ({G+8})", 4, "Save As asks before overwriting")
    c("Set ign to result of docio key with (11, 1, 27)")
    rd("first.txt", label="cancel overwrite preserves file")
    c("""Run dt dialog store with "first" """.rstrip())
    c("Set ign to result of docio key with (11, 1, 13)")
    eq(f"mem read u64 with ({G+8})", 0, "confirm overwrite completes")
    c("""Run dt putcontent with "current file update" """.rstrip())
    c("Set ign to result of docio store with (11, 1)")
    eq(f"mem read u64 with ({G+8})", 0, "Save updates current document")
    c(f"""Set en2 to result of fops put cstr with ({0x0C500000}, "current file update")""")
    rd("first.txt", 0x0C500000, "en2", label="current document read")

    c(f"Run dt loadbytes with {IN2}, (result of mem read u64 with (ctl plus 40))")
    special_name = "special (1) & #2 [x], 'y'!.txt"
    wr(special_name, label="write special-character filename")
    rd(special_name, IN2, "(result of mem read u64 with (ctl plus 40))", label="read special-character contents")
    for i, bad in enumerate(["../escape.txt", "bad?.txt", "bad:name.txt", "~docio.bak", "~DOCIO.TMP", "~docio.jnl", "."]):
        wr(bad, 0, overwrite=1, label=f"invalid or reserved filename {i+1} rejected")
        eq("docio last err", 6, f"invalid or reserved filename {i+1} error")
    eq(f"mem read u8 with ({B1-1})", 165, "writer guard preserved")
    eq(f"mem read u8 with ({B2-1})", 165, "reader guard preserved")
    end()

    begin(1)
    c("Set flim to result of mem read u64 with (ctl plus 8)")
    c("Set vid to result of docio mount")
    c("Run bblk fault reset")
    c("If flim is greater than 0")
    c("    Run bblk fault arm with (flim minus 1)")
    c("End if")
    c("Set written to result of dt dyn write with (1)")
    c("""Run uart puts with "DOC_RESULT" """.replace('"DOC_RESULT"', '"DOC_RESULT"'))
    c("""Run uart puts with "=" """)
    c("Run uart put dec with written")
    c("""Run uart putln with "" """)
    eq(f"bblk mem eq with ({B1}, {IN1}, (result of mem read u64 with (ctl plus 32)))", 1, "save leaves application buffer unchanged")
    end()

    begin(2)
    c("Run docio open with 11, 1")
    eq("docio last err", 0, "cold boot recovery succeeds")
    end()

    begin(3)
    c(f"Set readok to result of docio read file with (12, (result of mem read u64 with (ctl plus 48)), {IN2}, (result of mem read u64 with (ctl plus 40)))")
    c("""Run dt eq with readok, 1, "dynamic read succeeds" """)
    eq(f"dt matches with ({IN1}, (result of mem read u64 with (ctl plus 32)))", 1, "dynamic read matches exact bytes")
    end()

    begin(4)
    c(f"Run mem write u64 with ((result of docio slot with (12)) plus 16), 32")
    c(f"Run bblk copy with {B2}, {IN2}, 16")
    c(f"Run mem write u64 with {L2}, 16")
    eq("""dt read with (12, 0, "roundtrip.txt")""", 0, "oversized file read rejected")
    eq("docio last err", 5, "oversized file error")
    eq(f"dt matches with ({IN2}, 16)", 1, "oversized read preserves existing text")
    c(f"Run mem write u64 with ((result of docio slot with (12)) plus 16), {CAP}")
    wr("maximum.txt", label="write maximum readable file")
    rd("maximum.txt", label="read maximum readable file")
    c(f"Run mem write u8 with ({B1} plus (result of mem read u64 with ({L1}))), 90")
    c(f"Run mem write u64 with {L1}, ((result of mem read u64 with ({L1})) plus 1)")
    wr("too-large.txt", label="write file above read limit")
    eq("""dt read with (12, 0, "too-large.txt")""", 0, "file above global read limit rejected")
    eq(f"dt matches with ({IN1}, (result of mem read u64 with (ctl plus 32)))", 1, "global size failure preserves buffer")
    end()

    begin(5)
    c("Run mem write u64 with (wp plus 120), 1")
    c(f"Run docio remember with 11, 0, {IN2}, (result of mem read u64 with (ctl plus 40))")
    c("Set ign to result of docio store with (11, 1)")
    eq(f"mem read u64 with ({G+8})", 5, "disk full shows error dialog")
    eq("docio last err", 2, "disk full error")
    eq("mem read u64 with (wp plus 120)", 1, "disk full keeps unsaved state")
    eq(f"bblk mem eq with ({B1}, {IN1}, (result of mem read u64 with (ctl plus 32)))", 1, "disk full keeps unsaved text")
    end()

    begin(6)
    c("Set vid to result of docio mount")
    c("Set dp to result of bblk drv ptr with (0)")
    c("Run mem write u64 with (dp plus 8), 1")
    eq("""dt read with (12, 0, "roundtrip.txt")""", 1, "USB model reads document")
    for idx, (label, err) in enumerate([("removed", 8), ("read failure", 1), ("write failure", 1), ("flush failure", 1)]):
        c(f"Run mem write u64 with {CTL+256+idx*8}, 1")
        if idx in (0, 1):
            c(f"Run bblk copy with {B2}, {IN2}, 16")
            c(f"Run mem write u64 with {L2}, 16")
            eq("""dt read with (12, 0, "roundtrip.txt")""", 0, f"USB {label} rejects read")
            eq(f"dt matches with ({IN2}, 16)", 1, f"USB {label} preserves reader buffer")
        c("Run mem write u64 with (wp plus 120), 1")
        c(f"Run docio remember with 11, 0, {IN2}, (result of mem read u64 with (ctl plus 40))")
        c("Set ign to result of docio store with (11, 1)")
        eq(f"mem read u64 with ({G+8})", 5, f"USB {label} shows error dialog")
        eq("docio last err", err, f"USB {label} error code")
        eq("mem read u64 with (wp plus 120)", 1, f"USB {label} keeps unsaved state")
        eq(f"bblk mem eq with ({B1}, {IN1}, (result of mem read u64 with (ctl plus 32)))", 1, f"USB {label} preserves unsaved text")
        c(f"Run mem write u64 with {CTL+256+idx*8}, 0")
        c("Set ign to result of docio key with (11, 1, 27)")
        c(f"Run dt loadbytes with {IN2}, 16")
        wr("roundtrip.txt", overwrite=1, label=f"USB {label} allows later overwrite")
        c(f"Run dt loadbytes with {IN1}, (result of mem read u64 with (ctl plus 32))")
    c(f"Run mem write u64 with {WM+248}, {0x0C600000}")
    c(f"Run mem write u64 with {0x0C600000+2800}, 1")
    wr("roundtrip.txt", 0, overwrite=1, label="busy USB rejects write")
    eq("docio last err", 4, "busy USB error")
    c(f"Run mem write u64 with {0x0C600000+2800}, 0")
    c(f"Run mem write u64 with {WM+248}, 0")
    c("Run bblk mark drive ro with 0, 1")
    wr("roundtrip.txt", 0, overwrite=1, label="read-only drive rejects write")
    eq("docio last err", 7, "read-only drive error")
    c("Run bblk mark drive ro with 0, 0")
    wr("after-usb.txt", label="save succeeds after USB recovers")
    end()

    begin(7)
    wr("none.txt", 0, label="save without drive fails")
    eq("docio last err", 3, "missing drive error")
    end()

    begin(8)
    c("Run docio open with 11, 1")
    eq("docio last err", 1, "backup without journal reports error")
    wr("different.txt", 0, label="backup without journal blocks further writes")
    end()

    begin(9)
    wr("retry.txt", label="save succeeds after freeing disk space")
    end()

    return "\n".join(out) + "\n" + FINISH

def fsck(data: bytes, label: str, verbose=True):
    p = WORK / f"fsck-{os.getpid()}-{time.time_ns()}.img"
    try:
        p.write_bytes(data)
        r = run_cmd(["fsck.exfat", "-n", str(p)], check=False)
        if r.returncode:
            raise AssertionError(f"fsck.exfat {label}: {r.stdout}\n{r.stderr}")
    finally:
        p.unlink(missing_ok=True)
    if verbose:
        check(True, f"fsck.exfat {label}")

def verified(res, label):
    if re.search(r"^FAIL", res.log, re.M):
        print(res.log, flush=True)
        raise AssertionError(label)
    for line in res.log.replace("\r", "").splitlines():
        if line.startswith("PASS "):
            print(line, flush=True)
    return res

def directory_entries(img):
    """Yield (path, entry offset) for exFAT file entries."""
    fat = struct.unpack_from("<I", img, 80)[0]
    heap = struct.unpack_from("<I", img, 88)[0]
    ccnt = struct.unpack_from("<I", img, 92)[0]
    root = struct.unpack_from("<I", img, 96)[0]
    bps = 1 << img[108]
    spc = 1 << img[109]
    def chain(c, nfc=False):
        while 2 <= c < ccnt + 2:
            yield (heap + (c-2)*spc)*bps
            c = c+1 if nfc else struct.unpack_from("<I", img, fat*bps+c*4)[0]
    def walk(c, nfc, prefix):
        # Directory data is small in these fixtures.
        offsets = [off for base in chain(c, nfc) for off in range(base, base+bps*spc, 32)]
        for i, off in enumerate(offsets):
            if img[off] == 0:
                return
            if img[off] == 0x85:
                sc = img[off+1]
                se = offsets[i+1]
                raw = bytearray()
                for j in range(2, sc+1):
                    p = offsets[i+j]
                    raw += img[p+2:p+32]
                n = img[se+3]
                full = prefix + raw[:n*2].decode("utf-16le")
                yield full, [offsets[i+j] for j in range(sc+1)]
                if struct.unpack_from("<H", img, off+4)[0] & 0x10:
                    yield from walk(struct.unpack_from("<I", img, se+20)[0], bool(img[se+1] & 2), full+"/")
    yield from walk(root, False, "")

def fill_bitmap(img):
    data = bytearray(img)
    heap = struct.unpack_from("<I", data, 88)[0]
    root = struct.unpack_from("<I", data, 96)[0]
    bps = 1 << data[108]
    spc = 1 << data[109]
    def off(c): return (heap+(c-2)*spc)*bps
    start = None
    for p in range(off(root), off(root)+bps*spc, 32):
        if data[p] == 0x81:
            start = off(struct.unpack_from("<I", data, p+20)[0])
            break
    assert start is not None
    count = struct.unpack_from("<I", data, 92)[0]
    changed = []
    for i in range(count):
        p, bit = start+i//8, 1 << (i%8)
        if not data[p] & bit:
            data[p] |= bit
            changed.append((p, bit))
    return bytes(data), changed

def api_tests(crash=True):
    WORK.mkdir(parents=True, exist_ok=True)
    kernel = build(WORK, program(), usb_model=True)
    p = WORK / "blank.img"
    make_exfat_part(p, 4, "My Files")
    blank = p.read_bytes()
    def go(mode, disk, first=b"", second=b"", **kw):
        return run(kernel, WORK, mode=mode, disk=disk, first=first, second=second, **kw)

    basic = verified(go(0, blank, OLD, SPECIAL), "basic document operations")
    t = read_exfat_tree(basic.disk)
    expected = {
        "Documents/roundtrip.txt": OLD,
        "Documents/empty.txt": b"",
        "root.txt": OLD,
        "Documents/first.txt": b"current file update",
        "Documents/second.txt": b"saved under another name",
        "Documents/special (1) & #2 [x], 'y'!.txt": SPECIAL,
    }
    check(t == expected, "host readback of all basic documents", repr({k:len(v) for k,v in t.items()}))
    fsck(basic.disk, "basic documents")
    seed = basic.disk

    longdata = bytes((i*37+11) % 256 for i in range(65536))
    longname = "L"*235 + ".txt"
    r = verified(go(1, seed, longdata, longname.encode()), "long file write")
    check(read_exfat_tree(r.disk).get("Documents/"+longname) == longdata, "long binary file and 240-byte filename on disk")
    verified(go(3, r.disk, longdata, longname.encode()), "long file read after reboot")
    fsck(r.disk, "long file")

    r = verified(go(4, seed, longdata, SPECIAL), "file size limits")
    fsck(r.disk, "file size limits")

    full, changed = fill_bitmap(seed)
    r = verified(go(5, full, NEW, b"roundtrip.txt"), "disk full")
    check(read_exfat_tree(r.disk).get("Documents/roundtrip.txt") == OLD, "disk full preserves original file")
    freed = bytearray(r.disk)
    for pos, bit in changed:
        freed[pos] &= ~bit
    r = verified(go(2, bytes(freed)), "recovery after freeing disk space")
    fsck(r.disk, "recovered full disk")
    r = verified(go(9, r.disk, NEW), "retry after freeing space")
    check(read_exfat_tree(r.disk).get("Documents/retry.txt") == NEW, "retry after disk full persisted")
    fsck(r.disk, "retry after disk full")

    r = verified(go(6, seed, NEW, b"roundtrip.txt"), "USB failures")
    r = verified(go(2, r.disk), "recovery after USB failures")
    check(read_exfat_tree(r.disk).get("Documents/after-usb.txt") == NEW, "USB recovery save persisted")
    fsck(r.disk, "USB failure recovery")
    verified(go(7, None, NEW), "no drive")

    if not crash:
        return

    cases = [("new document", "Documents/new.txt", b"new.txt", None),
             ("overwrite", "Documents/roundtrip.txt", b"roundtrip.txt", OLD)]
    for label, path, name, original in cases:
        normal = go(1, seed, NEW, name)
        assert "FAIL" not in normal.log, normal.log
        total = int(re.search(r"DOC_WRITES (\d+)", normal.log)[1])
        assert re.search(r"DOC_RESULT=1\b", normal.log), normal.log
        check(total > 0 and read_exfat_tree(normal.disk).get(path) == NEW,
              f"{label} baseline completes in {total} writes")

        def one(cut):
            interrupted = go(1, seed, NEW, name, fault=cut+1)
            assert "FAIL" not in interrupted.log, interrupted.log
            before = read_exfat_tree(interrupted.disk)
            recovered = go(2, interrupted.disk)
            assert "FAIL" not in recovered.log, recovered.log
            after = read_exfat_tree(recovered.disk)
            got = after.get(path)
            ok = got in ((None, NEW) if original is None else (original, NEW))
            ok = ok and not any(Path(k).name.startswith("~docio.") for k in after)
            for k, v in read_exfat_tree(seed).items():
                if k != path and after.get(k) != v:
                    ok = False
            fsck(recovered.disk, f"{label} cut {cut}", verbose=False)
            middle = before.get("Documents/~docio.bak") == OLD and path not in before
            return cut, ok, middle, interrupted.disk

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(one, range(total)))
        for cut, ok, _, _ in results:
            if not ok:
                raise AssertionError(f"{label}: power cut after {cut} writes lost or renamed data")
        check(True, f"{label}: power cut at all {total} write steps recovered with fsck.exfat")
        if original is not None:
            middle = [x for x in results if x[2]]
            check(bool(middle), "power cuts include overwrite with original moved to backup")
            broken = bytearray(middle[0][3])
            for off in dict(directory_entries(broken))["Documents/~docio.jnl"]:
                broken[off] &= 0x7F
            r = verified(go(8, bytes(broken), NEW), "unknown backup")
            after = read_exfat_tree(r.disk)
            check(after.get("Documents/~docio.bak") == OLD and "Documents/different.txt" not in after,
                  "unknown backup remains preserved and is not renamed")

def e2e_kernel():
    configured = os.environ.get("KERNEL_IMG")
    if configured:
        p = Path(configured).resolve()
        assert p.is_file(), p
        return p
    # Build the packed desktop separately; this kernel is only for testing.
    env = dict(os.environ, BOREALIS_TEST_DISK_MOD="kernel/borealis_test_disk_on.flow")
    subprocess.run(["bash", "scripts/build-pi4-image.sh"], cwd=ROOT, env=env, check=True,
                   stdout=subprocess.DEVNULL)
    p = WORK / "kernel8-testdisk.img"
    shutil.copy2(ROOT / "build/kernel8.img", p)
    return p

def e2e_tests():
    import verify_borealis_files_e2e as e
    import verify_borealis_storage as storage
    WORK.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    kernel = e2e_kernel()
    ew = WORK / "e2e"
    ew.mkdir(parents=True, exist_ok=True)
    e.WORK = ew
    e.KERNEL = kernel
    storage.WORK.mkdir(parents=True, exist_ok=True)
    disk = ew / "disk.img"
    layout = make_borealis_mbr_disk(disk)
    lba, sectors = layout["P4"]
    start, size = lba*512, sectors*512

    class UI:
        def __init__(self, path):
            self.s = e.BootedSession(path)
            try:
                self.s.wait_serial(b"INPUT_LOOP_READY", timeout=90)
                self.s.drain(.5)
                self.launch()
            except BaseException:
                self.s.close()
                raise
        def u(self, addr):
            return struct.unpack("<q", self.s.mem(addr, 8))[0]
        def key(self, data, delay=.18):
            self.s.ser.sendall(data)
            self.s.drain(delay)
        def launch(self):
            for _ in range(4):
                if self.win():
                    return
                self.key(b"\x1b[29~", .4)
                self.key(b"flowcode", .5)
                self.key(b"\r", 1.0)
                if self.win():
                    return
                self.key(b"\x1b", .3)
            raise AssertionError("FlowCode window did not open")
        def win(self):
            for i in range(8):
                p = WM+512+i*256
                if self.u(p) and self.u(p+16) == 8:
                    return p
            return 0
        def dirty(self):
            p = self.win()
            assert p, "FlowCode window missing"
            return self.u(p+120)
        def editor(self):
            return self.u(WM+216)+32768
        def text(self):
            ed = self.editor()
            return self.s.mem(ed+256, self.u(ed+32))
        def dialog(self):
            return self.u(G+8)
        def filename(self):
            return self.s.mem(G+88, self.u(G+24))
        def client(self):
            x,y,w,h = self.s.window(8)
            return x+1,y+48,w-2,h-49
        def click(self, rx, ry):
            x,y,_,_ = self.client()
            self.screen_click(x+rx, y+ry)
        def screen_click(self, x, y):
            # Separate press and release so a dropped terminator cannot merge the two reports.
            self.s.ser.sendall(f"\x1b[<0;{x};{y}M".encode())
            self.s.drain(0.25)
            self.s.ser.sendall(f"\x1b[<0;{x};{y}m".encode())
            self.s.drain(0.4)
        def dialog_click(self, rx, height=280):
            _,_,w,h = self.client()
            dw=min(520,w-32)
            dx=(w-dw)//2
            dy=(h-height)//2
            self.click(dx+rx,dy+height-56+18)
        def close_click(self, choice):
            _,_,w,h=self.client()
            dw=min(440,w-32)
            dx=(w-dw)//2
            dy=(h-176)//2
            rx={"save":70,"discard":200,"cancel":dw-75}[choice]
            self.click(dx+rx,dy+176-54+18)
        def save_dialog(self, name):
            self.click(470,26)
            assert self.dialog()==1, ("Save As dialog",self.dialog())
            self.key(b"\x01")
            self.key(name.encode(), .3)
        def saveas(self, name):
            self.save_dialog(name)
            self.key(b"\r",.7)
        def files(self):
            out=ew/"dump.img"
            self.s.dump_disk(out,disk.stat().st_size)
            data=out.read_bytes()[start:start+size]
            return data
        def select(self, name):
            self.key(b"\x0f",.6)
            assert self.dialog()==3, ("Open dialog",self.dialog())
            count=self.u(G+64)
            names=[]
            for i in range(count):
                p=G+8192+i*320
                names.append(self.s.mem(p+80,self.u(p+72)).decode())
            assert name in names,(name,names)
            for _ in range(names.index(name)+1):
                self.key(b"\x1b[B")
            assert self.filename().decode()==name,(self.filename(),name)
        def shot(self, theme, name):
            self.s.drain(.3)
            path=SHOTS/f"flowcode-{theme}-{name}.png"
            self.s.screenshot(path)
        def close(self):
            self.s.close()

    ui=UI(disk)
    try:
        initial=ui.text()
        typed=initial
        ui.key(b"# E2E ", .6)
        typed=ui.text()
        # If the first keys were dropped, wait once more before typing again so a
        # late delivery cannot be duplicated by an immediate retry.
        if b"# E2E " not in typed:
            ui.s.drain(1.0)
            typed=ui.text()
        if b"# E2E " not in typed:
            ui.key(b"# E2E ", .8)
            typed=ui.text()
        check(ui.dirty()==1 and typed!=initial and b"# E2E " in typed,"booted FlowCode accepts typed text")
        ui.key(b"\x13",.5)
        check(ui.dialog()==1,"Ctrl+S opens Save dialog for new document")
        ui.key(b"\x01")
        ui.key(b"hello (1)!",.3)
        ui.shot("dark","save")
        ui.key(b"\r",.8)
        check(ui.dialog()==0 and ui.dirty()==0,"Enter saves FlowCode document")
        check(read_exfat_tree(ui.files()).get("Documents/hello (1)!.flow")==typed,"booted save writes exact document")

        for arrow in [b"\x1b[D",b"\x1b[C",b"\x1b[A",b"\x1b[B"]:
            ui.key(arrow)
        check(ui.dirty()==0 and ui.text()==typed,"booted arrow keys preserve saved state")

        ui.key(b"Z")
        updated=ui.text()
        ui.key(b"\x13",.8)
        check(ui.dialog()==0 and ui.dirty()==0 and read_exfat_tree(ui.files())["Documents/hello (1)!.flow"]==updated,
              "Ctrl+S overwrites current document")

        ui.key(b"Y")
        copied=ui.text()
        ui.saveas("second")
        t=read_exfat_tree(ui.files())
        check(t.get("Documents/second.flow")==copied and t.get("Documents/hello (1)!.flow")==updated,
              "booted Save As preserves original and creates copy")

        ui.saveas("hello (1)!")
        check(ui.dialog()==4,"booted Save As prompts before overwrite")
        ui.shot("dark","overwrite")
        ui.key(b"\x1b")
        check(read_exfat_tree(ui.files())["Documents/hello (1)!.flow"]==updated,"Escape cancels booted overwrite")

        ui.select("hello (1)!.flow")
        ui.key(b"\x1b")
        check(ui.dialog()==0 and ui.text()==copied,"Escape cancels booted Open dialog")
        ui.select("hello (1)!.flow")
        ui.key(b"\x1b[B")
        check(ui.filename()==b"second.flow","down arrow changes Open selection")
        ui.key(b"\x1b[A")
        ui.key(b"\r",.7)
        check(ui.dialog()==0 and ui.text()==updated and ui.dirty()==0,"arrow keys and Enter open selected document")

        ui.key(b"Q")
        changed=ui.text()
        ui.select("second.flow")
        ui.key(b"\r",.5)
        check(ui.dialog()==6 and ui.text()==changed,"Open warns before replacing unsaved text")
        ui.dialog_click(520-75)
        check(ui.dialog()==3 and ui.text()==changed,"cancel unsaved Open warning preserves text")
        ui.key(b"\x1b")

        ui.key(b"\x17",.5)
        check(ui.u(WM+416)==((ui.win()-WM-512)//256+1),"Ctrl+W opens unsaved close dialog")
        ui.shot("dark","close")
        ui.key(b"\x1b")
        check(ui.u(WM+416)==0 and ui.text()==changed,"Escape cancels close")

        ui.saveas("bad?")
        check(ui.dialog()==5 and ui.dirty()==1 and ui.text()==changed,"invalid filename shows error and preserves text")
        ui.shot("dark","error")
        ui.key(b"\x1b")

        ui.screen_click(1860,22)
        ui.screen_click(1614,182)
        ui.s.key(b"\x1b")
        check(ui.u(WM+336)==1,"Quick Settings switches to light theme")

        ui.save_dialog("light copy")
        ui.shot("light","save")
        ui.key(b"\x1b")
        ui.saveas("second")
        check(ui.dialog()==4,"light theme overwrite prompt")
        ui.shot("light","overwrite")
        ui.key(b"\x1b")
        ui.key(b"\x17",.5)
        check(ui.u(WM+416)!=0,"light theme close prompt")
        ui.shot("light","close")
        ui.key(b"\x1b")
        ui.saveas("bad?")
        check(ui.dialog()==5,"light theme error dialog")
        ui.shot("light","error")
        ui.key(b"\x1b")

        # Save from the unsaved-open warning, then open the requested file.
        ui.select("second.flow")
        ui.key(b"\r",.5)
        check(ui.dialog()==6,"Open warning shown in light theme")
        ui.dialog_click(70)
        check(ui.dialog()==0 and ui.text()==copied and read_exfat_tree(ui.files())["Documents/hello (1)!.flow"]==changed,
              "Save before opening saves changes and opens requested file")

        ui.key(b"X")
        discarded=ui.text()
        ui.select("hello (1)!.flow")
        ui.key(b"\r",.5)
        ui.dialog_click(200)
        check(ui.text()==changed and discarded!=changed and read_exfat_tree(ui.files())["Documents/second.flow"]==copied,
              "Don't save before opening discards only unsaved edits")

        ui.saveas("second")
        ui.key(b"\r",.8)
        check(ui.dialog()==0 and read_exfat_tree(ui.files())["Documents/second.flow"]==changed,
              "confirming overwrite replaces existing file")

        ui.key(b"F")
        final=ui.text()
        ui.key(b"\x17",.5)
        ui.close_click("save")
        ui.s.drain(.6)
        check(ui.win()==0,"Save from close dialog closes FlowCode")
        data=ui.files()
        check(read_exfat_tree(data).get("Documents/second.flow")==final,"Save from close dialog persists document")
        fsck(data,"booted FlowCode session")
        out=ew/"dump.img"
        reboot=ew/"reboot.img"
        reboot.write_bytes(out.read_bytes())
    finally:
        ui.close()

    ui=UI(reboot)
    try:
        ui.select("second.flow")
        ui.key(b"\r",.7)
        check(ui.dialog()==0 and ui.text()==final and ui.dirty()==0,"saved document opens after full reboot")
        ui.key(b"\x17",.5)
        check(ui.win()==0,"Ctrl+W closes unchanged saved document")
    finally:
        ui.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--api-only",action="store_true")
    parser.add_argument("--e2e-only",action="store_true")
    args=parser.parse_args()
    WORK.mkdir(parents=True,exist_ok=True)
    if not args.e2e_only:
        api_tests()
    if not args.api_only:
        e2e_tests()
    print("BOREALIS_DOCIO_DONE")

if __name__=="__main__":
    main()
