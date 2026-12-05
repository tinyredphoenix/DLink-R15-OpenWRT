# R15 A1 firmware inventory

**Latest verified release pair: `ffdc7fdbf30f` SquashFS sysupgrade + `b28a1283` (`precheckv36`) initramfs bridge.**
The `ffdc7fdbf30f` build fixes the `r15-logger` / `r15-crashlog` `stat` crash and adds `rtl8192fe.bench_mgmt_ack_on_reclaim` (persistently enabled via `/etc/modules.d/99-rtl8192fe-ack` in the [install guide](../INSTALL-GUIDE.md)), resolving 2.4 GHz AP client joins.

| Image | Bytes | SHA-256 | Intended use |
| --- | ---: | --- | --- |
| `openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin` (`b28a1283`) | 5,329,138 | `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36` | Stage-1 OEM-to-OpenWrt bridge flashed to inactive `ubi_k1`. Not an OEM or recovery upload. |
| `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` (`ffdc7fdbf30f`, run `47513335701`) | 9,543,937 | `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd` | Current verified Bank-0 permanent SquashFS + sysupgrade image (`stat` fixed; 2.4 GHz AP verified with `bench_mgmt_ack_on_reclaim=1`). |

Archived baseline: [precheckv36 (`b28a1283`)](r15-a1/precheckv36/README.md) and its [pinned source snapshots](r15-a1/precheckv36/source/README.md).

See the [install guide](../INSTALL-GUIDE.md) (or [docs/INSTALL-GUIDE.md](../docs/INSTALL-GUIDE.md)) before selecting any image.
A router already on the native port does not need the `initramfs` bridge
for an update — use only `squashfs-sysupgrade.bin`. The release binaries contain
no per-unit factory calibration.
