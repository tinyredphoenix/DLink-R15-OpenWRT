# Native OpenWrt for D-Link R15 A1

**Community development preview · Linux 6.18.64 · `realtek/rtl960x` · `dlink,r15-a1`**

A board port of upstream OpenWrt and Linux for the **D-Link R15 hardware
revision A1**. It runs a native Linux kernel rather than reusing the D-Link
OEM kernel. The project-authored **RTL8192FE PCIe driver** was written from
scratch for Linux/mac80211, using hardware reference material. The **RTL8852AE
5 GHz** radio uses upstream `rtw89` with this project's R15 board and
factory-calibration integration.

Maintainer and project author: [**tinyredphoenix**](https://github.com/tinyredphoenix).

> [!WARNING]
> This is unofficial, experimental firmware, not an OpenWrt or D-Link
> release. It is provided as-is. You are responsible for deciding whether to
> flash it and for your own backups and recovery. Flashing can erase settings
> or leave the router unbootable. **Do not use either project image in the OEM
> upgrade UI or D-Link recovery page.** No public stock-to-OpenWrt procedure
> has been qualified. The pinned baseline has a known 2.4 GHz client-join
> regression.

## What works on the verified baseline

| Area | Status on the exact `precheckv36` build |
| --- | --- |
| Boot and storage | One R15 A1 booted Bank-0 SquashFS with a writable overlay. Cold boot, software reset, physical Reset, and OpenWrt failsafe were observed on that unit. |
| Wired networking | Wired LAN, DHCP, and basic routing/NAT passed in the tested topology. PPPoE, FTTH/VLAN, bridges, and repeater profiles are not all qualified. |
| 5 GHz Wi-Fi | Upstream STA and downstream AP worked concurrently; two clients completed WPA and DHCP and one passed traffic checks. |
| 2.4 GHz Wi-Fi | The native driver registers and sends frames, but clients failed to join in the baseline. TX status reported a missing ACK even when the air capture showed one. |
| Calibration and identity | The generic image derives radio calibration from the device's own factory data and regenerated it after reset on the test unit. It contains no private calibration blobs. MAC-offset parity against OEM remains to be verified. |
| Diagnostics | Failsafe was exercised. The baseline logger and crashlog have a missing `stat` dependency; later changes are bench candidates, not verified fixes. |

## Download, build, or contribute

- [Install and upgrade guide](docs/INSTALL-GUIDE.md) — choose the correct route for stock versus already-installed OpenWrt.
- [Firmware downloads and status](releases/README.md) — select the verified baseline or track a newer candidate.
- [Verified baseline files](releases/r15-a1/precheckv36/README.md) — exact firmware, SHA-256 checksums, source revision, and evidence limits.
- [Exact source archives](releases/r15-a1/precheckv36/source/README.md) — R15 changes and the pinned OpenWrt, packages, and LuCI trees.
- [Current qualification status](docs/STATUS.md) and [reproducible build guide](docs/GENERIC-RELEASE.md).
- [RTL8192FE driver design](openwrt-overlay/rtl8192fe/README.md) and [contributing](CONTRIBUTING.md).
- [Issues, AI-assisted contributions, and candidate releases](docs/COMMUNITY-RELEASE.md), plus a concise [agent guide](AGENTS.md).

The recovery initramfs is a separate bench artifact. Once native OpenWrt is
installed, the intended update is the board-specific **SquashFS sysupgrade**
image; there is no reason to reflash the bridge for routine updates.

## Source and licensing

See [source and license notes](docs/SOURCE-AND-LICENSES.md) for the exact distinction between working-tree source and the archived images.

This is a device port, not a new Linux kernel or a rewrite of upstream
OpenWrt. Original project code is identified by SPDX headers; Linux,
OpenWrt, LuCI, feeds, and firmware retain their own licenses. The public
build uses redistributable companion firmware and does not distribute D-Link
OEM flash dumps, credentials, or per-unit factory data. D-Link's OEM
materials are available separately from [D-Link support](https://support.dlink.com/ProductInfo.aspx?m=R15).
