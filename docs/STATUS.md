# R15 A1 qualification status

**Unofficial development preview, not a stable public release.** Use the
[install and upgrade guide](INSTALL-GUIDE.md), not the archived engineering
flash notes, to select an image and determine whether your path is qualified.

## Evidence by build

- **Verified baseline:** [precheckv36](../releases/r15-a1/precheckv36/README.md),
  firmware source `b28a1283`, tested on one R15 A1. Bank-0 boot, cold boot,
  wired DHCP, OpenWrt failsafe, software reset, physical Reset, and calibration
  regeneration passed on that unit. 5 GHz AP and upstream STA worked
  concurrently.
- **Known baseline bugs:** 2.4 GHz downstream clients joined 0/6 in the
  controlled WPA2 test. The monitor capture showed an air ACK, but hostapd
  received a failed TX status. Diagnostics also had a missing `stat`
  dependency. Neither the radio registration nor the successful 5 GHz test
  clears the 2.4 GHz release blocker.
- **Bench work:** The imported working tree contains diagnostic, uplink LED, and scan-recovery changes. Its optional
  management-status workaround is a bench A/B test, not a production ACK
  fix. The images are not promoted into this verified baseline.
- **Open gates:** Real 2.4 GHz TX outcome and client traffic; settings-preserving
  update to a distinct image; full role, MAC parity, and radio qualification;
  and a supported stock first-install path with verified recovery. See
  [FIRST-INSTALL.md](FIRST-INSTALL.md) and [TESTING.md](TESTING.md).

Do not carry hardware PASS claims across to a new image or another device.
See the [firmware inventory](../releases/README.md) for source and binary distinctions.

## Tracked Overlay Artifacts
- [openwrt-target.patch](../openwrt-overlay/openwrt-target.patch) & [rtl8198d_dlink_r15-a1.dts](../openwrt-overlay/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts) — Base R15 DTS and target definitions
- [g6-draft/README.md](../openwrt-overlay/g6-draft/README.md) — `0001` GMAC, `0002` SquashFS/sysupgrade, `0003` `rtl8192fu-firmware`, `r15-g6-packages.config`, [build-release.sh](../openwrt-overlay/g6-draft/build-release.sh), [verify-release-image.sh](../openwrt-overlay/g6-draft/verify-release-image.sh), and [automation/](../openwrt-overlay/g6-draft/automation/README.md)
- [efuse-nvmem](../openwrt-overlay/efuse-nvmem/r15_efuse_nvmem.c) + [package Makefile](../openwrt-overlay/package/kernel/r15-efuse-nvmem/Makefile) + [900-wifi-rtw89-efuse-nvmem-overlay.patch](../openwrt-overlay/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch) — NVMEM calibration overlay (`1,536 B` + mandatory scalar checks)
- [901-wifi-rtw89-fw-convert-element-id-endianness-in-debug.patch](../openwrt-overlay/patches/901-wifi-rtw89-fw-convert-element-id-endianness-in-debug.patch) — Big-endian FW element ID fix
- [902-wifi-rtw89-add-nohwcrypt-module-param.patch](../openwrt-overlay/patches/902-wifi-rtw89-add-nohwcrypt-module-param.patch) — **DEBUG ONLY — DO NOT UPSTREAM** (excluded from `build-release.sh`)
- [rtl8192fe](../openwrt-overlay/rtl8192fe/) & [package Makefile](../openwrt-overlay/package/kernel/rtl8192fe/Makefile) — Hardened `mac80211` `rtl8192fe` driver (`+rtl8192fu-firmware`)
- [gen_8852ae_efuse.py](../stage2-cal/gen_8852ae_efuse.py) & [gen_8192fe_cal.py](../stage2-cal/gen_8192fe_cal.py) — Offline calibration generators
