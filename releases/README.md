# R15 A1 Firmware Inventory

**Current verified release pair:**
1. **Stage-1 Bridge (`initramfs`, from `precheckv36` / `b28a1283`):** OEM-to-OpenWrt RAM bridge (`< 6 MiB`).
2. **Latest Verified Bank-0 SquashFS + Sysupgrade (`ffdc7fdbf30f`, CI run `47513335701`):** Permanent OpenWrt `6.18.64` image (`stat` crash loop fixed; 2.4 GHz AP verified with `bench_mgmt_ack_on_reclaim=1`).

Both images are tracked directly in this repository and published on [GitHub Releases](https://github.com/tinyredphoenix/DLink-R15-OpenWRT/releases).

| Artifact | Bytes | SHA-256 | Role |
| --- | ---: | --- | --- |
| [Stage-1 `initramfs` bridge (`b28a1283`)](r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin) | 5,329,138 | `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36` | Flash once to inactive `ubi_k1` from OEM `1.06.10` Telnet to enter OpenWrt SSH. Not an OEM or `/upg` upload. |
| [Latest verified SquashFS sysupgrade (`ffdc7fdbf30f`)](r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin) | 9,543,937 | `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd` | Flash permanently to Bank 0 from `initramfs` (`sysupgrade -n`), or upgrade existing Bank-0 OpenWrt (`sysupgrade`). |
| [Archived `precheckv36` SquashFS (`b28a1283`)](r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin) | 9,543,937 | `f609e51493ace8bae6d0c930ac506fc68dcda813f2543345e5013e07653ff03b` | Archived Bank-0 boot/56-test baseline (superseded by `ffdc7fdbf30f`). |

- **Source & Provenance**:
  - Latest build details: [releases/r15-a1/ffdc7fdbf30f/README.md](r15-a1/ffdc7fdbf30f/README.md) & [CANDIDATE-ffdc7fdbf30f-PROVENANCE.md](../evidence/verification/CANDIDATE-ffdc7fdbf30f-PROVENANCE.md)
  - Baseline pinned source tarballs (`openwrt.tar.gz`, `luci.tar.gz`, `packages.tar.gz`, `r15-overlay.tar.gz`): [releases/r15-a1/precheckv36/source/README.md](r15-a1/precheckv36/source/README.md)
  - Full install, Wi-Fi activation, and OEM recovery decryption instructions: [INSTALL-GUIDE.md](../INSTALL-GUIDE.md)
