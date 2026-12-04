# R15 A1 firmware inventory

**Latest completed and verified public pair: [precheckv36](r15-a1/precheckv36/README.md).**
A distinct newer [sysupgrade-only bench build](https://github.com/tinyredphoenix/OWRTNative-R15/actions/runs/47412405226)
is tracked separately. The working source in this repository contains the
bench fixes; it is **not** the source revision of the archived v36 binaries.
Do not assume a candidate has fixed hardware behavior until its exact
digest is linked to fresh evidence.

| Image | Bytes | SHA-256 | Intended use |
| --- | ---: | --- | --- |
| [v36 initramfs kernel](r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin) | 5,329,138 | `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36` | The exact generic bridge used for the one-unit bench migration. Not an OEM or recovery upload. |
| [v36 SquashFS sysupgrade](r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin) | 9,543,937 | `f609e51493ace8bae6d0c930ac506fc68dcda813f2543345e5013e07653ff03b` | Verified one-unit Bank-0 boot/reset baseline, with known 2.4 GHz and logger issues. |

See the [install guide](../docs/INSTALL-GUIDE.md) before selecting any image.
A router already on the native port does not need the initramfs bridge
for an update. Neither image is a supported public OEM migration artifact.
The verified pair and the [pinned source snapshots](r15-a1/precheckv36/source/README.md)
ship with checksums and exact build provenance. They contain no per-unit
factory calibration.
