# Native OpenWrt for D-Link R15 A1

**Community development preview · Linux 6.18.64 · `realtek/rtl960x` · `dlink,r15-a1`**

A native board port of upstream OpenWrt and Linux `6.18.64` for the **D-Link R15 hardware revision A1** (`RTL960x` SoC). Rather than reusing the legacy D-Link `4.4.x` OEM kernel or proprietary blobs, we built and integrated the hardware drivers and platform plumbing from scratch for mainline Linux/mac80211.

Maintainer and project author: [**tinyredphoenix**](https://github.com/tinyredphoenix).

> [!WARNING]
> This is unofficial, experimental firmware, not an OpenWrt or D-Link release. It is provided as-is. You are responsible for backups, recovery, and deciding whether to flash it. **Do not upload either project image into the D-Link OEM Web UI (`Management > Upgrade`) or the U-Boot `/upg` recovery page.** Use the two-step `initramfs` bridge + `squashfs-sysupgrade` flow documented in the [Install Guide](INSTALL-GUIDE.md).

## Drivers & Platform Support Built for This Port

- **`rtl8192fe` (2.4 GHz PCIe Wi-Fi)**: Project-authored `mac80211` driver written from scratch for Linux `6.18.64` using hardware reference material.
- **`rtw89` NVMEM eFuse integration (5 GHz RTL8852AE)**: Upstream `rtw89` paired with custom R15 board and factory-calibration NVMEM eFuse integration.
- **`r15-calibration`**: On-router calibration extractor that reads the device's own `ubi_Config` (`config_hs.xml`) at first boot and after every factory reset to generate `/lib/firmware/rtw89/r15-8852ae-efuse.bin` (`1536` B) and `/lib/firmware/rtlwifi/r15-8192fe-cal.bin` (`124` B) — zero private calibration blobs are shipped in the firmware.
- **`rtl960x-gmac` & Target Board Support**: Native `dlink,r15-a1` DTS, NAND/UBI Bank-0 layout, LEDs, buttons (WPS failsafe / Reset), and wired switch/GMAC support.

## Tested Modes & Verification Status

### Bench-Verified (Build `ffdc7fdbf30f` + `b28a1283` `initramfs` Bridge)

| Area | Status |
| --- | --- |
| **OEM → OpenWrt migration** | Verified on R15 A1 (`OEM 1.06.10` → `b28a1283` `initramfs` in `ubi_k1` → permanent Bank-0 SquashFS `sysupgrade`, and `sysupgrade -v` to `ffdc7fdbf30f`). |
| **Boot, storage & reset** | Bank-0 SquashFS + writable `rootfs_data` overlay, cold power-cycle, `firstboot -y`, physical Reset (6–8s), WPS `preinit` failsafe, and automatic calibration regeneration (`124` B + `1536` B) all passed. |
| **Wired networking & NAT** | Wired LAN (`lan1`–`lan3`), DHCP, and NAT/routing verified. |
| **5 GHz Wi-Fi (`rtw89_8852ae`)** | Concurrent upstream STA + downstream AP verified with WPA2/WPA3, DHCP, and internet traffic. |
| **2.4 GHz Wi-Fi (`rtl8192fe`)** | Verified client join, DHCP, and internet traffic on `ffdc7fdbf30f` with `bench_mgmt_ack_on_reclaim=1` enabled (see [Install Guide](INSTALL-GUIDE.md) for the one-line persistent `/etc/modules.d/99-rtl8192fe-ack` config). |
| **Diagnostics & stability** | `r15-logger` / `r15-crashlog` `stat` crash fixed in `ffdc7fdbf30f` (`0` logger crashes, `0` `dmesg`/`logread` errors). 56-test stress suite passed on the `b28a1283` baseline. |

### Owner-Tested Operating Modes

Reported working in real-world testing by the project maintainer:
- **Native OpenWrt downstream router / AP** (dual-band routing, NAT, firewall)
- **Wireless repeater mode** (wireless upstream STA + downstream AP / WDS)
- **Wired repeater / AP mode** (Ethernet upstream backhaul)
- **Adblocking** (on-router DNS adblock filtering)

## Download, build, or contribute

- **[GitHub Releases](https://github.com/tinyredphoenix/DLink-R15-OpenWRT/releases)** — download the current verified `squashfs-sysupgrade.bin` (`ffdc7fdbf30f`) and the OEM-to-OpenWrt `initramfs-kernel.bin` bridge (`b28a1283`).
- **[OEM-to-OpenWrt Install Guide](INSTALL-GUIDE.md)** and **[docs/INSTALL-GUIDE.md](docs/INSTALL-GUIDE.md)** — human + AI assistant runbooks, OEM backup steps, 2.4 GHz persistent module option, and OEM `/upg` recovery instructions.
- **[Firmware downloads and status](releases/README.md)** — image digests, release provenance, and archived `precheckv36` files.
- **[Current qualification status](docs/STATUS.md)** and **[reproducible build guide](docs/GENERIC-RELEASE.md)**.
- **[RTL8192FE driver design](openwrt-overlay/rtl8192fe/README.md)** and **[contributing](CONTRIBUTING.md)**.
- **[Issues, AI-assisted contributions, and candidate releases](docs/COMMUNITY-RELEASE.md)**, plus a concise **[agent guide](AGENTS.md)**.

The `initramfs` image is only used for the initial OEM-to-OpenWrt transition (or recovery). Once native OpenWrt is installed on Bank 0, routine updates use only the board-specific **SquashFS sysupgrade** image.

## Source and licensing

See [source and license notes](docs/SOURCE-AND-LICENSES.md) for the exact distinction between working-tree source and the archived images.

This is a device port, not a new Linux kernel or a rewrite of upstream OpenWrt. Original project code is identified by SPDX headers; Linux, OpenWrt, LuCI, feeds, and firmware retain their own licenses. The public build uses redistributable companion firmware and does not distribute D-Link OEM flash dumps, credentials, or per-unit factory data. D-Link's OEM materials are available separately from [D-Link support](https://support.dlink.com/ProductInfo.aspx?m=R15).
