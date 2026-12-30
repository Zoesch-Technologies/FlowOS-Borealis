#!/usr/bin/env bash
# FlowOS-Pi v1.0.0 verification: source purity, kernel sanity, microSD image integrity,
# and a live QEMU raspi4b boot with desktop + Wi-Fi settings views.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PASS=0
FAIL=0
ok()   { echo "  [PASS] $*"; PASS=$((PASS+1)); }
bad()  { echo "  [FAIL] $*"; FAIL=$((FAIL+1)); }

echo "=== FlowOS-Pi verification ==="

echo "--- [1/5] Source purity: no C / C++ / Rust / assembly files ---"
FOREIGN="$(find . -path ./.git -prune -o -type f \( -name '*.c' -o -name '*.h' -o -name '*.rs' -o -name '*.S' -o -name '*.s' -o -name '*.asm' \) -print)"
if [ -z "$FOREIGN" ]; then ok "zero .c/.h/.rs/.S/.s/.asm files in repo"; else bad "foreign source files found:"; echo "$FOREIGN"; fi

echo "--- [2/5] Branding: no banned legacy strings ---"
# Patterns are assembled at runtime so this script itself stays free of the banned strings.
W1="pu"; W1="${W1}re"; W2="fl"; W2="${W2}ow"
BANNED="$(grep -rIl -i -e "${W1} ${W2}" -e "${W1}-${W2}" -e "100% ${W1} ${W2}" --exclude-dir=.git . || true)"
if [ -z "$BANNED" ]; then ok "zero banned legacy branding strings in repo"; else bad "banned strings found in:"; echo "$BANNED"; fi

echo "--- [3/5] Kernel sanity: aarch64-linux-gnu-objdump on build/kernel8.img ---"
if [ ! -f build/kernel8.img ]; then
    bad "build/kernel8.img missing (run scripts/build-pi4-image.sh)"
else
    KSIZE=$(stat -c %s build/kernel8.img)
    RAW=build/pi4/kernel8.raw
    [ -f "$RAW" ] || RAW=build/kernel8.img
    DIS="$(aarch64-linux-gnu-objdump -D -b binary -m aarch64 "$RAW" 2>&1)"
    NINSN=$(printf '%s\n' "$DIS" | grep -cE '^\s+[0-9a-f]+:\s+[0-9a-f]{8}\s' || true)
    NBAD=$(printf '%s\n' "$DIS" | grep -c '\.inst' || true)
    echo "  kernel8.img size: $KSIZE bytes, decoded instructions: $NINSN, undecodable words: $NBAD"
    if [ "$KSIZE" -gt 4096 ] && [ "$NINSN" -gt 1000 ]; then ok "kernel8.img disassembles as AArch64"; else bad "kernel8.img too small or not disassemblable"; fi
    # Entry stub: the Pi firmware jumps to 0x80000; the first instructions set up the stack.
    printf '%s\n' "$DIS" | sed -n 8,12p | sed 's/^/    /'
fi

echo "--- [4/5] microSD image: MBR partition table + FAT32 boot/firmware files ---"
IMG=build/flowos-pi4.img
if [ ! -f "$IMG" ]; then
    bad "$IMG missing (run scripts/build-pi4-image.sh)"
else
    MBR="$(python3 - "$IMG" <<'PYEOF'
import struct, sys
with open(sys.argv[1], "rb") as f:
    m = f.read(512)
    sig = m[510:512] == b"\x55\xaa"
    p1 = m[446:462]; p2 = m[462:478]
    p1_type = p1[4]; p1_lba, p1_len = struct.unpack("<II", p1[8:16])
    p2_type = p2[4]; p2_lba, p2_len = struct.unpack("<II", p2[8:16])
    f.seek(p1_lba * 512)
    b = f.read(512)
    fat32 = b[82:90] == b"FAT32   " and b[510:512] == b"\x55\xaa"
print("sig=%d p1type=%02x p1lba=%d p1len=%d p2type=%02x p2lba=%d fat32=%d" % (sig, p1_type, p1_lba, p1_len, p2_type, p2_lba, fat32))
PYEOF
)"
    echo "  $MBR"
    case "$MBR" in
        "sig=1 p1type=0c p1lba=2048 "*) ok "MBR signature 0x55AA, partition 1 is FAT32 LBA (0x0C) at LBA 2048" ;;
        *) bad "MBR partition table unexpected" ;;
    esac
    case "$MBR" in *"fat32=1"*) ok "partition 1 boot sector is FAT32" ;; *) bad "partition 1 is not FAT32" ;; esac
    OFF=$((2048 * 512))
    check_file() {
        local path="$1" ref="$2"
        local tmp; tmp="$(mktemp)"
        if mtype -i "$IMG@@$OFF" "::$path" > "$tmp" 2>/dev/null; then
            if [ -n "$ref" ]; then
                if cmp -s "$tmp" "$ref"; then ok "$path present, $(stat -c %s "$tmp") bytes, matches $ref"
                else bad "$path differs from $ref"; fi
            else
                ok "$path present, $(stat -c %s "$tmp") bytes"
            fi
        else
            bad "$path missing from FAT32 boot partition"
        fi
        rm -f "$tmp"
    }
    check_file /start4.elf firmware/boot/start4.elf
    check_file /fixup4.dat firmware/boot/fixup4.dat
    check_file /bcm2711-rpi-4-b.dtb firmware/boot/bcm2711-rpi-4-b.dtb
    check_file /config.txt build/bootfs/config.txt
    check_file /flowwifi.bin build/bootfs/flowwifi.bin
    check_file /kernel8.img build/kernel8.img
    check_file /firmware/brcm/brcmfmac43455-sdio.bin firmware/brcm/brcmfmac43455-sdio.bin
    check_file /firmware/brcm/brcmfmac43455-sdio.txt firmware/brcm/brcmfmac43455-sdio.txt
    check_file /firmware/brcm/brcmfmac43455-sdio.clm_blob firmware/brcm/brcmfmac43455-sdio.clm_blob
fi

echo "--- [5/5] Live boot: qemu-system-aarch64 -M raspi4b ---"
qemu-system-aarch64 --version | head -1 | sed 's/^/  /'
SER="$(mktemp)"; MON="$(mktemp -u)"; rm -f "$MON"
qemu-system-aarch64 -M raspi4b -kernel build/kernel8.img -drive file="$IMG",if=sd,format=raw \
    -device loader,addr=0x00f00000,data=1431127377,data-len=4 \
    -device loader,addr=0x00f00004,data=1414743380,data-len=4 \
    -serial "unix:$SER,server" -display none -monitor "unix:$MON,server,nowait" \
    > build/qemu-verify-stdout.log 2>&1 &
QP=$!
python3 - "$SER" "$MON" build/qemu-serial.log <<'PYEOF'
import socket, sys, time, os
ser_path, mon_path, log_path = sys.argv[1:4]
def connect(p):
    for _ in range(50):
        try:
            s = socket.socket(socket.AF_UNIX); s.connect(p); s.settimeout(0.5); return s
        except OSError:
            time.sleep(0.2)
    raise SystemExit("cannot connect to " + p)
ser = connect(ser_path); mon = connect(mon_path)
log = b""
def drain(t):
    global log
    end = time.time() + t
    while time.time() < end:
        try:
            d = ser.recv(65536)
            if d: log += d
        except socket.timeout:
            pass
def m(c):
    mon.sendall((c + "\n").encode()); time.sleep(1.5)
    try: mon.recv(65536)
    except socket.timeout: pass
drain(12)
os.makedirs("artifacts", exist_ok=True)
m("screendump build/desktop.ppm")
ser.sendall(b"2"); drain(3)
m("screendump build/wifi.ppm")
ser.sendall(b"1"); drain(2)
m("quit")
open(log_path, "wb").write(log)
PYEOF
wait $QP 2>/dev/null
rm -f "$SER" "$MON"
sed 's/^/    /' build/qemu-serial.log
for marker in "BOOT_START" "CURRENT_EL=1" "GIC400_OK" "PQC_SELFTEST_OK" "FB_OK 1280x720" "EMMC2_OK FAT32=1" \
              "FW_BIN=609309" "NVRAM_RAW=2074" "NVRAM_PACK=1748" "CLM=2676" "DESKTOP_RENDERED_OK" "VIEW_WIFI_SETTINGS_OK"; do
    if grep -qF "$marker" build/qemu-serial.log; then ok "serial marker: $marker"; else bad "missing serial marker: $marker"; fi
done
python3 - <<'PYEOF' 2>/dev/null || echo "  (screenshot conversion skipped)"
from PIL import Image
Image.open("build/desktop.ppm").save("artifacts/flowos-pi-desktop.png")
Image.open("build/wifi.ppm").save("artifacts/flowos-pi-wifi.png")
print("  screenshots: artifacts/flowos-pi-desktop.png, artifacts/flowos-pi-wifi.png")
PYEOF

echo "=== Result: $PASS passed, $FAIL failed ==="
[ "$FAIL" -eq 0 ] && echo "FLOWOS-PI VERIFY: ALL CHECKS PASSED" && exit 0
echo "FLOWOS-PI VERIFY: FAILED"; exit 1
