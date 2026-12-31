# Borealis 2026123107 integrated apps preview
Native Pi 4 (4 GB) candidate built from 3105 corrected network bootstrap.
Sources include GrokBot FlowWord 05a2a3c7, Fonts fbcd169d, latest JS f71fe3d, Browser 449eec1; three-way conflict resolution preserved 3105 native stream, key/lineage, numeric keypad and OTA.
- Exact cached and uncached builds, native QEMU interactive desktop, 4 partition filesystem verification, matching 144 font, license, manifest files on P1, blank Wi-Fi file.
- 19 FlowWord vectors; 39 font checks (108 font faces), 30 JS vectors; 130 keycode/focus checks including numeric keypad and modifiers; 46 OTA model checks; 8 native packet stream checks; 13,619 statically checked wide memory accesses; browser cryptographic known-answer checks and local HTML/CSS/media/form parsing.
- Production browser bridge is disabled. HTTPS and executable JS/form POST are not qualified on hardware and fail closed; test-only fixture JS executes. No authenticated Internet or physical hardware result is asserted.
- Font files ship with the full P1 image; existing kernel-only OTA cannot deliver the new font files. No signed live update was published. New apps may require the full image for fonts.
- The physical hardware test remains necessary, and all release-gate suites/physical OTA acceptance remain pending. Use a spare USB drive and back up data; flashing erases selected drive. 

- Full native FlowWord test-disk E2E: 14 passed, 0 failed, including typing, bold/undo/redo, date prompt, actual Save As, checking FWD1 and text on modeled disk, and unsaved-close protections.
