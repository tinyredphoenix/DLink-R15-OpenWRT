# R15 A1 qualification status

**Unofficial development preview, not a stable public release.** Use the
[install and upgrade guide](INSTALL-GUIDE.md), not the archived engineering
flash notes, to select an image and determine whether your path is qualified.

## Evidence by build

- **Current verified release (`ffdc7fdbf30f` sysupgrade + `b28a1283` initramfs):**
  - [`openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin`](../releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin) (`9,543,937` B, SHA-256 `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd`, CI run `47513335701`) paired with the `b28a1283` `initramfs` bridge (`5,329,138` B, SHA-256 `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36`).
  - **Bench-verified (`evidence/`):** `sysupgrade -v` from `b28a1283`, `r15-logger` / `r15-crashlog` `stat` fix (`0` crashes, `0` `dmesg`/`logread` errors), 5 GHz concurrent AP+STA, and 2.4 GHz AP client join + DHCP + internet traffic with `bench_mgmt_ack_on_reclaim=1` (persisted via `/etc/modules.d/99-rtl8192fe-ack`). See [56-TEST-STRESS-REPORT.md](../evidence/verification/56-TEST-STRESS-REPORT.md).
  - **Maintainer-reported usage:** Native OpenWrt downstream router/AP, wireless repeater mode, wired repeater mode, and adblocking, with reported multi-day (7-day reported) practical operation without errors (note: multi-day continuous logs are maintainer-reported rather than archived in `evidence/`).
- **Archived baseline ([precheckv36](../releases/r15-a1/precheckv36/README.md), `b28a1283`):** Tested on one R15 A1 for OEM-to-OpenWrt migration (`ubi_k1` `initramfs` → Bank-0 SquashFS), cold boot, wired DHCP, OpenWrt failsafe, `firstboot`, physical Reset, calibration regeneration, and 56-test stress suite. Had the `stat` dependency bug and 2.4 GHz management-ACK issue (both resolved in `ffdc7fdbf30f`).
- **Open gates & known limitations:** Native C2H TX-report handling in `rtl8192fe` without needing `bench_mgmt_ack_on_reclaim=1`, Wi-Fi disabled by default after fresh flash/reset until configured, untested ISP PPPoE/802.1Q VLAN combinations, full 1 Gbps NAT benchmarks, and `ODM`+0/1/2 MAC parity audits. See [FIRST-INSTALL.md](FIRST-INSTALL.md) and [TESTING.md](TESTING.md).

Do not carry hardware PASS claims across to an untested build or hardware revision.
See the [firmware inventory](../releases/README.md) for source and binary distinctions.

## Tracked Overlay Artifacts
- [openwrt-target.patch](../openwrt-overlay/openwrt-target.patch) & [rtl8198d_dlink_r15-a1.dts](../openwrt-overlay/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts) — Base R15 DTS and target definitions
- [g6-draft/README.md](../openwrt-overlay/g6-draft/README.md) — `0001` GMAC, `0002` SquashFS/sysupgrade, `0003` `rtl8192fu-firmware`, `r15-g6-packages.config`, [build-release.sh](../openwrt-overlay/g6-draft/build-release.sh), [verify-release-image.sh](../openwrt-overlay/g6-draft/verify-release-image.sh), and [automation/](../openwrt-overlay/g6-draft/automation/README.md)
- [efuse-nvmem](../openwrt-overlay/efuse-nvmem/r15_efuse_nvmem.c) + [package Makefile](../openwrt-overlay/package/kernel/r15-efuse-nvmem/Makefile) + [900-wifi-rtw89-efuse-nvmem-overlay.patch](../openwrt-overlay/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch) — NVMEM calibration overlay (`1,536 B` + mandatory scalar checks)
- [901-wifi-rtw89-fw-convert-element-id-endianness-in-debug.patch](../openwrt-overlay/patches/901-wifi-rtw89-fw-convert-element-id-endianness-in-debug.patch) — Big-endian FW element ID fix
- [902-wifi-rtw89-add-nohwcrypt-module-param.patch](../openwrt-overlay/patches/902-wifi-rtw89-add-nohwcrypt-module-param.patch) — **DEBUG ONLY — DO NOT UPSTREAM** (excluded from `build-release.sh`)
- [rtl8192fe](../openwrt-overlay/rtl8192fe/) & [package Makefile](../openwrt-overlay/package/kernel/rtl8192fe/Makefile) — Hardened `mac80211` `rtl8192fe` driver (`+rtl8192fu-firmware`)
- [gen_8852ae_efuse.py](../stage2-cal/gen_8852ae_efuse.py) & [gen_8192fe_cal.py](../stage2-cal/gen_8192fe_cal.py) — Offline calibration generators
