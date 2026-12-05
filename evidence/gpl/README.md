# GPL Compliance, Source Provenance & Clean-Room Reference Audit

## 1. Zero OEM Kernel Modules or Proprietary Blobs

This port runs **upstream OpenWrt (`realtek/rtl960x`) and Linux `6.18.64`** — **not** D-Link's legacy Linux `4.4.140` OEM kernel or binary `.ko` drivers.

Because D-Link's stock OEM `.ko` drivers cannot load on Linux `6.18.64` and lack modern `mac80211` features (WPA3-SAE, modern DSA switch control, `SQM/CAKE`, standard `hostapd` multi-VIF, 4-address WDS interoperability, modern firewall4/`nftables`), the project authored original drivers, patches, and calibration plumbing specifically for mainline Linux `6.18.64`:

| Component | Source in Repository | License (`SPDX`) | How It Was Built |
| --- | --- | --- | --- |
| **2.4 GHz `rtl8192fe` PCIe driver** | [`openwrt-overlay/rtl8192fe/`](../../openwrt-overlay/rtl8192fe/README.md) | `GPL-2.0-only` | Written from scratch for Linux `6.18.64` / `backports-7.2` `mac80211`, informed by hardware register reference docs and clean-room behavior analysis. |
| **5 GHz `rtw89` NVMEM eFuse & BE fixes** | [`openwrt-overlay/efuse-nvmem/`](../../openwrt-overlay/efuse-nvmem/r15_efuse_nvmem.c), [`openwrt-overlay/patches/`](../../openwrt-overlay/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch) | `GPL-2.0` / `GPL-2.0-only` | Upstream Linux `rtw89` integrated with custom R15 NVMEM eFuse overlay reader + MIPS big-endian debug/DT fixes. |
| **`r15-calibration` on-router extractor** | [`stage2-cal/`](../../stage2-cal/prepare_r15_calibration.py), [`0002` patch](../../openwrt-overlay/g6-draft/0002-realtek-dlink-r15-a1-g6-squashfs-sysupgrade.patch) | `GPL-2.0-only` / `GPL-2.0-or-later OR MIT` | Extracts unit RF calibration read-only from the router's own `ubi_Config` partition (`config_hs.xml`) at boot; no unit calibration is bundled in firmware images. |
| **`rtl960x-gmac`, DTS & platform scripts** | [`0001` GMAC patch](../../openwrt-overlay/g6-draft/0001-net-ethernet-rtl960x_gmac-add-tx-csum-and-sg.patch), [`openwrt-target.patch`](../../openwrt-overlay/openwrt-target.patch), [`rtl8198d_dlink_r15-a1.dts`](../../openwrt-overlay/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts) | `GPL-2.0-only` / `GPL-2.0-or-later OR MIT` | Native `dlink,r15-a1` device tree, GMAC checksum/SG erratum fixes, Bank-0 attach-only UBI `sysupgrade`, 10s WPS preinit failsafe, `r15-led`, and `r15-logger`. |
| **Companion radio firmware** | Upstream `linux-firmware` (`rtlwifi/rtl8192fufw.bin` v7.3, `rtw89/rtw8852a_fw.bin`) | `LICENCE.rtlwifi_firmware.txt` | Redistributable upstream `linux-firmware` microcode. Vendor GPL `rtl8192Ffw.bin` v5.0 lacks a standalone redistribution grant and is **excluded**. |

## 2. Corresponding Source Archives & Pinned Upstream Trees

To satisfy GPLv2 Section 3 corresponding-source requirements for distributed binaries:

1. **All project-authored overlay source, patches, DTS, configs, build scripts, and tests** live directly in this repository (`openwrt-overlay/`, `stage2-cal/`, `tests/`, `.github/scripts/`).
2. **Pinned upstream OpenWrt / Linux / packages / LuCI revisions** for the current verified build (`ffdc7fdbf30f`, matching `precheckv36` pins):
   - `openwrt/openwrt`: `5fb8f35f600bd62eae98e20783343972ecfd96ed` (Linux `6.18.64`, `realtek/rtl960x`)
   - `openwrt/packages`: `b8aaef49a306783d6c5b96e7fdb19338ad53695a`
   - `openwrt/luci`: `48f93bd9beb6060f9950b261e494f16f572e1a2b`
3. **Packaged source tarballs** for the baseline `precheckv36` build are archived directly in [`releases/r15-a1/precheckv36/source/`](../../releases/r15-a1/precheckv36/source/README.md) (`openwrt.tar.gz`, `luci.tar.gz`, `packages.tar.gz`, `r15-overlay.tar.gz`, `REVISIONS.tsv`, `SHA256SUMS`).

## 3. Official D-Link Vendor GPL References & Structural Audit Notes

Per [`CONTRIBUTING.md`](../../CONTRIBUTING.md), this repository does **not** republish files copied from D-Link's vendor GPL tarball, OEM binaries, or stripped signing keys. Contributors needing the official vendor GPL archive can download it directly from D-Link:

- **D-Link Product Support (R15)**: https://support.dlink.com/ProductInfo.aspx?m=R15
- **D-Link Technical Support GPL Portal**: https://tsd.dlink.com.tw/
- **D-Link GPL Archive Index**: https://dlink-gpl.s3.amazonaws.com/

Sanitized structural and hardware-register audit notes derived from inspecting the vendor GPL directory tree are kept here for engineering and AI-agent reference:
- [gpl-top-dirs.txt](gpl-top-dirs.txt) — Top-level vendor GPL directory tree layout
- [gpl-kernel-config-highlights.txt](gpl-kernel-config-highlights.txt) — OEM Linux `4.4.x` kernel config highlights
- [gpl-8198d-nand-wdt-tc.txt](gpl-8198d-nand-wdt-tc.txt) — `RTL8198D` NAND, watchdog, and timer hardware register reference notes
- [gpl-nand-wdt-toolchain.txt](gpl-nand-wdt-toolchain.txt) — OEM NAND/WDT toolchain directory references
- [gpl-wifi-and-toolchain.txt](gpl-wifi-and-toolchain.txt) — OEM Wi-Fi & toolchain inventory
- [gpl-8852-toolchain-listing.txt](gpl-8852-toolchain-listing.txt) — `RTL8852AE` SDK directory listing
- [bsp_rtl9607c-files.txt](bsp_rtl9607c-files.txt) — OEM BSP file path reference list
