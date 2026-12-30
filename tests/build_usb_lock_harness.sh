#!/usr/bin/env bash
# Builds the USB lock harness kernel (build/pi4/lock.img). Test build only:
# links the RAM-model CSW hook (tests/borealis_usb_csw_hook.flow).
set -euo pipefail
cd "$(dirname "$0")/.."
FLOW_DIR="${FLOW_DIR:-/workspace/astral-review/flow-90cf4f2}"
mkdir -p build/pi4
cat > build/pi4/lock-stubs.flow << 'STUB'
Define k clear mem with ptr as whole number and nbytes as whole number
    Set i to 0
    While i is below nbytes
        Run mem write u64 with (ptr plus i), 0
        Increase i by 8
    End while
End definition
Define pi boot stage with msg as text
    Return
End definition
Define mbox call with buf as whole number and chan as whole number returning whole number
    Return 0
End definition
Define emmc2 read sector with st as whole number and lba as whole number and dst as whole number returning whole number
    Return 0
End definition
STUB
cat build/pi4/lock-stubs.flow kernel/bcm2711_uart.flow kernel/pcie_bcm2711.flow kernel/pcie_firmware_pi4.flow \
    kernel/usb_xhci_arm64_full.flow kernel/usb_msc_pi4.flow kernel/fat32_usb_pi4.flow kernel/vault_notes_pi4.flow \
    kernel/borealis_block_hw_pi4.flow tests/borealis_usb_csw_hook.flow tests/borealis_usb_lock_vectors.flow > build/pi4/lock-all.flow
{ printf 'arm64-pi4\n1\n'; wc -l < build/pi4/lock-all.flow | tr -d ' '; cat build/pi4/lock-all.flow; } > build/pi4/lock.in
env -i PATH="" build/bin/flowc_pi4 < build/pi4/lock.in > build/pi4/lock.hex
grep -q '^FLOW_ARM64_HEX_BEGIN$' build/pi4/lock.hex || { grep FLOW_ERR build/pi4/lock.hex; exit 1; }
"$FLOW_DIR/build/hex2bin" FLOW_ARM64_HEX_BEGIN FLOW_ARM64_HEX_END < build/pi4/lock.hex > build/pi4/lock.img
echo "built build/pi4/lock.img"
