#!/usr/bin/env bash
# USB MSC lock / save harness: builds the test kernel with the RAM-model hook
# and runs tests/verify_borealis_usb_lock.py. Expected: 78 passed, 0 failed.
set -euo pipefail
cd "$(dirname "$0")/.."
bash tests/build_usb_lock_harness.sh
python3 tests/verify_borealis_usb_lock.py
