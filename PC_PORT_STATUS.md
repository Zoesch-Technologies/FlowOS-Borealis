# FlowOS 2 Borealis — PC x86-64 port (development)

This branch is an explicit starting point for the standard PC port, not a bootable x86-64 release. The inherited baseline is the native Raspberry Pi 4 alpha and still contains AArch64 drivers and build scripts. No x86-64 hardware support or production certification is claimed for Borealis.

Port goals: reuse shared Flow APIs and application services; add the x86-64 compiler/kernel boot path, UEFI boot/install target, memory and interrupt management, generic USB/storage/network/display drivers, and architecture-specific regression and physical PC acceptance tests. Do not flash the Pi image to a PC.

Keep architecture-specific changes on this branch; only verified portable changes should be reconciled into main.
