#!/usr/bin/env python3
"""Decode arrows and Ctrl keys and run the actual desktop consumers in QEMU."""
from __future__ import annotations
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from borealis_doc_harness import *

def static_check():
    bad = []
    # Compare variables that carry decoded key events against the former arrow codes.
    pat = re.compile(r'\b(?:ch|chone|kch|ascii|asc|keycode|kcode|key|keyin|kbkey|evch|evkey)\s+is\s+'
                     r'(?:not\s+|at least\s+|at most\s+|below\s+|above\s+|greater than\s+)?(17|18|19|20)\b')
    for f in source_list():
        fn = ""
        for n, line in enumerate((ROOT / f).read_text().splitlines(), 1):
            code = line.split("#", 1)[0] if '"' not in line else line
            if code.startswith("Define "):
                fn = code
            m = pat.search(code)
            if m:
                # Actual Ctrl shortcuts are intentional; legacy arrow mappings are not.
                if f == "kernel/borealis_apps_pi4.flow" and fn.startswith("Define bwm app key ") and code.strip() == "If ch is 19":
                    continue
                if f == "kernel/borealis_flowword_pi4.flow" and fn.startswith("Define fw key inner ") and code.strip() in ("Otherwise if ch is 18 or ch is 146", "Otherwise if ch is 19 or ch is 147"):
                    continue
                bad.append(f"{f}:{n}: {line.strip()}")
            if re.search(r'(arrows?\s*(?:=|:)?\s*17\s*[.\-]|17\s*=\s*left|19\s*=\s*up|20\s*=\s*down)', line, re.I):
                bad.append(f"{f}:{n}: {line.strip()}")
    assert not bad, "Old arrow key codes remain:\n" + "\n".join(bad)
    print("PASS no remaining old arrow-code references in the kernel", flush=True)

def main():
    static_check()
    work = ROOT / "build/pi4/keycodes"
    body = []
    def eq(expr, expected, label):
        body.append(f'    Run dt eq with (result of {expr}), {expected}, "{label}"')
    def mem(addr, value):
        body.append(f"    Run mem write u64 with ({addr}), {value}")
    def call(s):
        body.append("    " + s)

    body += ["Define kernel main", "    Run pi uart0 init", "    Run dt reset",
             "    Set slot to 1",
             "    Set wp to result of bwm slot ptr with (slot)"]
    arrows = [("up",82,"A",243),("down",81,"B",244),("left",80,"D",245),("right",79,"C",246)]
    for name, usage, seq, code in arrows:
        eq(f"xhci hid usage ascii with ({usage}, 0)", code, f"USB {name}")
        eq(f"xhci hid modified ascii with ({usage}, 1, 1)", {80:168,79:169}.get(usage,code), f"USB modified {name}")
        body.append(f"    Run dt uart load with {ord(seq)}")
        eq("bwm uart decode esc with (0, 0)", code, f"serial {name}")
    for letter in "qrstonwas":
        usage = ord(letter) - 97 + 4
        eq(f"xhci hid modified ascii with ({usage}, 0, 1)", ord(letter)-96, f"USB Ctrl+{letter.upper()}")
    eq("xhci hid modified ascii with (22, 1, 1)", 249, "USB Ctrl+Shift+S")
    eq("xhci hid modified ascii with (22, 1, 0)", ord("S"), "USB Shift+S")
    for usage, char in [(84,"/"),(85,"*"),(86,"-"),(87,"+"),(88,"\r"),*[(i, str(i-88)) for i in range(89,98)],(98,"0"),(99,"."),(103,"=")]:
        eq(f"xhci hid usage ascii with ({usage}, 0)", ord(char), f"USB numeric keypad usage {usage}")

    call("Run bfiles ensure init")
    call("Set tab to result of bfiles tab ptr with (0)")
    mem("tab plus 144", 5)
    mem("tab plus 80", 2)
    for code, label in [(17,"Ctrl+Q"),(18,"Ctrl+R"),(19,"Ctrl+S"),(20,"Ctrl+T")]:
        eq(f"bapp files key with (slot, {code})", 0, f"Files ignores {label}")
        eq("mem read u64 with (tab plus 80)", 2, f"Files selection unchanged by {label}")
    eq("bapp files key with (slot, 243)", 1, "Files up handled")
    eq("mem read u64 with (tab plus 80)", 1, "Files up moves selection")
    eq("bapp files key with (slot, 244)", 1, "Files down handled")
    eq("mem read u64 with (tab plus 80)", 2, "Files down moves selection")

    fs=0x0B000000
    us=fs+4096
    ss=fs+16384
    call(f"Run bblk clear with {fs}, 32768")
    mem(fs, 1)
    for code in range(17,21):
        eq(f"ui focus key with ({fs}, 0, {code}, 1280, 720)", "0 minus 1", f"desktop focus ignores control {code}")
        eq(f"mem read u64 with ({fs})", 1, f"desktop focus unchanged by control {code}")
    eq(f"ui focus key with ({fs}, 0, 244, 1280, 720)", "0 minus 2", "desktop focus down")
    call(f"Set focused to result of mem read u64 with ({fs})")
    eq(f"ui focus key with ({fs}, 0, 246, 1280, 720)", "0 minus 2", "desktop focus right")
    eq(f"ui focus key with ({fs}, 0, 245, 1280, 720)", "0 minus 2", "desktop focus left")
    # Restore through the same sequence as the desktop focus vectors.
    mem(fs, 1)
    call(f"Set ignored to result of ui focus key with ({fs}, 0, 244, 1280, 720)")
    eq(f"ui focus key with ({fs}, 0, 243, 1280, 720)", "0 minus 2", "desktop focus up")
    eq(f"mem read u64 with ({fs})", 1, "desktop focus returns upward")

    call(f"Run ui wifi init with {us}")
    mem(ss, 2)
    mem(ss+8, 3)
    mem(ss+24, 1)
    mem(us+56, 1)
    for code in range(17,21):
        eq(f"ui wifi key with ({us}, {ss}, {code}, 1, 0)", 0, f"Wi-Fi ignores control {code}")
        eq(f"mem read u64 with ({us+56})", 1, f"Wi-Fi unchanged by control {code}")
    eq(f"ui wifi key with ({us}, {ss}, 243, 1, 0)", 1, "Wi-Fi up handled")
    eq(f"mem read u64 with ({us+56})", 0, "Wi-Fi up moves selection")
    eq(f"ui wifi key with ({us}, {ss}, 244, 1, 0)", 1, "Wi-Fi down handled")
    eq(f"mem read u64 with ({us+56})", 1, "Wi-Fi down moves selection")

    for app, doc in [(8,0)]:
        st=APPBASE+32768
        mem(st,0)
        mem(st+32+doc*8,0)
        mem(st+64+doc*8,0)
        for c in [65,10,66]:
            call(f"Set ignored to result of ui editor key with ({st}, {app}, {c})")
        mem("wp plus 120",0)
        for name,_,_,code,expected in [
            ("left",0,0,245,2),("right",0,0,246,3),("up",0,0,243,1),("down",0,0,244,3)]:
            eq(f"bwm app key with (slot, {app}, {code})",1,f"app {app} {name} handled")
            eq(f"mem read u64 with ({st+64+doc*8})",expected,f"app {app} {name} moves caret")
            eq(f"mem read u64 with ({st+32+doc*8})",3,f"app {app} {name} preserves content")
            eq("mem read u64 with (wp plus 120)",0,f"app {app} {name} keeps document saved")
        for code in [17,18,20] + ([] if app==8 else [19]):
            eq(f"bwm app key with (slot, {app}, {code})",0,f"app {app} control {code} is not navigation")
        call(f"Set ignored to result of bwm app key with (slot, {app}, 67)")
        eq("mem read u64 with (wp plus 120)",1,f"app {app} typing marks document unsaved")

    # Rich FlowWord now owns a distinct document buffer, not the old editor slot.
    call("Run bfnt init")
    call("Run fw init")
    call("Run fw new doc")
    call("Set wb to result of fw base")
    for c in [65,66,67]:
        eq(f"bwm app key with (slot, 11, {c})", 1, f"FlowWord types {chr(c)}")
    eq("mem read u64 with (wb plus 8)", 3, "FlowWord length after typing")
    eq("mem read u64 with (wb plus 16)", 3, "FlowWord cursor after typing")
    eq("bwm app key with (slot, 11, 245)", 1, "FlowWord left handled")
    eq("mem read u64 with (wb plus 16)", 2, "FlowWord left moves caret")
    eq("bwm app key with (slot, 11, 246)", 1, "FlowWord right handled")
    eq("mem read u64 with (wb plus 16)", 3, "FlowWord right moves caret")
    eq("bwm app key with (slot, 11, 18)", 1, "FlowWord Ctrl+R alignment handled")
    eq("mem read u64 with (wb plus 16)", 3, "FlowWord Ctrl+R is not arrow")
    eq("bwm app key with (slot, 11, 19)", 1, "FlowWord Ctrl+S save handled")
    eq("mem read u64 with (wb plus 8)", 3, "FlowWord Ctrl+S preserves text")
    eq("mem read u64 with (wb plus 16)", 3, "FlowWord Ctrl+S is not arrow")
    for usage,code in [(11,136),(12,137),(13,138),(40,155),(79,169),(80,168)]:
        eq(f"xhci hid modified ascii with ({usage}, 0, 1)",code,f"USB rich editor Ctrl usage {usage}")
    for usage,code in [(79,165),(80,164),(81,167),(82,166)]:
        eq(f"xhci hid modified ascii with ({usage}, 1, 0)",code,f"USB rich editor Shift usage {usage}")

    for code in [17,18,19,20,243,244,245,246]:
        for app in [3]:
            call(f"Set ignored to result of ui app key with ({APPBASE}, {app}, {code})")
            eq(f"mem read u64 with ({APPBASE+128})",0,f"Notes ignores control or arrow {code}")

    helper = f"""Define dt uart load with finalch as whole number
    Set qb to {CTL+512}
    Run mem write u64 with qb, 2
    Run mem write u64 with (qb plus 8), 0
    Run mem write u8 with (qb plus 16), 91
    Run mem write u8 with (qb plus 17), finalch
End definition
"""
    kernel=build(work, INIT+helper+"\n".join(body)+FINISH, uart_queue=True)
    res=run(kernel,work,timeout=60)
    report(res)
    assert res.log.count("PASS ") == sum(1 for l in body if "Run dt eq" in l)
    print("BOREALIS_KEYCODES_DONE")

if __name__ == "__main__":
    main()
