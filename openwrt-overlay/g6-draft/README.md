# Gate G6 Release Build & Qualification Artifacts (`dlink,r15-a1`)

> [!IMPORTANT]
> **Single consolidated release tree (`exp1_`):** All build, verification, and qualification scripts live under this directory. The clean reproducible `6.18.64` SquashFS build (`aeaed5c8fe13d2995ea49d773070251c12a4a9d1990ffbacce5b0dc6e131e625`) is **offline-verified only**; on-device flashing and data-path qualification are **NOT YET RUN** (previous results from earlier binaries are **not** carried forward).

## 1. Consolidated Patch Queue & Packages

1. [../openwrt-target.patch](../openwrt-target.patch) & [../target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts](../target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts) — Base R15 board/DTS definition (`ODM` NVMEM cells, PCIe RC0/RC1).
2. [0001-net-ethernet-rtl960x_gmac-add-tx-csum-and-sg.patch](0001-net-ethernet-rtl960x_gmac-add-tx-csum-and-sg.patch) — RTL960x GMAC TX checksum offload & SG/GSO (`DESC_LEN_MASK` 4095 bounds check, `dma_set_max_seg_size`, `skb_checksum_help()`, `skb_put_padto()`, lock-free DMA prep).
3. [0002-realtek-dlink-r15-a1-g6-squashfs-sysupgrade.patch](0002-realtek-dlink-r15-a1-g6-squashfs-sysupgrade.patch) — SquashFS rootfs/sysupgrade (`ubi_k0`/`ubi_r0`, attach-only `platform.sh`, `ramoops@e000000` + `pstore`/`r15-crashlog`, `r15-logger`, `r15-irq-affinity`, `r15-led` + 4-LED DTS, `uboot-envtools` `dlink,r15-a1`, `10 s` failsafe).
4. [0003-linux-firmware-add-rtl8192fu-firmware.patch](0003-linux-firmware-add-rtl8192fu-firmware.patch) — Exposes upstream `rtlwifi/rtl8192fufw.bin` (`31,136 B`, `LICENCE.rtlwifi_firmware.txt`) from OpenWrt `linux-firmware` as `rtl8192fu-firmware` (selected automatically by `kmod-rtl8192fe` via [../package/kernel/rtl8192fe/Makefile](../package/kernel/rtl8192fe/Makefile)).
5. [r15-g6-packages.config](r15-g6-packages.config) — Clean target/package config fragment (`dlink_r15-a1`, SquashFS, `TARGET_PREINIT_TIMEOUT=10`, `kmod-r15-efuse-nvmem`, `kmod-rtw89-8852ae`, `kmod-rtl8192fe`, `wpad-mbedtls`, `kmod-wireguard`/`wireguard-tools`, `luci`, `sqm-scripts`, `usteer`, `iperf3`). Always apply onto an **empty** `.config` and run `make defconfig` under `umask 022` so unrelated profile packages (`mt7915e`, `airoha-en8811h`, `eip197`) are never inherited.

## 2. Reproducible Build & Offline Image Verification

- [build-release.sh](build-release.sh): Pins OpenWrt (`5fb8f35f600bd62eae98e20783343972ecfd96ed`), `packages` (`b8aaef49a306783d6c5b96e7fdb19338ad53695a`), and `luci` (`48f93bd9beb6060f9950b261e494f16f572e1a2b`), clears any prior `files/`/overlay/`.config`/`root-realtek` drift, normalizes `go-w` permissions on source checkouts, generates `rtw89/r15-8852ae-efuse.bin` (`1536 B`) and `rtlwifi/r15-8192fe-cal.bin` (`124 B`) from unit `config_hs.xml`, builds cleanly, and invokes the offline verifier.
- [verify-release-image.sh](verify-release-image.sh): Unpacks `sysupgrade.bin`, checks `CONTROL` (`BOARD=dlink_r15-a1`), verifies `kernel` (`<= 6 MiB`, uImage LZMA, `Linux version 6.18.64`, `bootargs`, `dlink,r15-a1` DTB, `ramoops`, exact 5 GHz PCI/NVMEM binding), extracts `root` with `unsquashfs4`, rejects world-writable files or non-R15 kernel modules/firmware bloat, checks all expected `6.18.64` `.ko` modules and R15 scripts, validates calibration headers/CRC32/bounds, and checks `.config` + `.manifest`.

## 3. Clean Image Inventory (`6.18.64` SquashFS Build)

| Artifact | Size (B) | SHA-256 | Notes |
|---|---|---|---|
| `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` | `9,543,939` | `aeaed5c8fe13d2995ea49d773070251c12a4a9d1990ffbacce5b0dc6e131e625` | Verified offline via `verify-release-image.sh` |
| `kernel` (inside sysupgrade tar) | `3,500,569` | `84c9f12789a8a0383c743cdd9422740d99deea7210f28d07dd032bde27b23275` | `< 6,291,456 B`, CRCs `0x3d8305db`/`0x6586a807` (`12,101,977 B` LZMA + DTB) |
| `root` (`SquashFS`, inside tar) | `6,029,316` | `1aeba70727254fa6917ee59c1ba247280f74829c70becd135c46e25031da4534` | `0` world-writable entries, `78` ELF32 MSB MIPS `.ko` modules |
| `openwrt-realtek-rtl960x-dlink_r15-a1.manifest` | `4,981` | `61091be80889867957faec7569dffb20d6d886e5fd3cc8fd8663ca62825a915e` | `158` packages (`0` `mt7915`/`airoha`/`eip197`) |
| `rtl8192fufw.bin` (in rootfs) | `31,136` | `3001f8b50176ede76d0cde20c7c7ff84ebe12331049e65e1a1a768b1d45b74de` | From `rtl8192fu-firmware` package |
| `rtw8852a_fw.bin` (in rootfs) | — | `7eb1fe457f5a704b7a4f05a66c67cfa6af2f1142566b640c8e402445d04b0159` | From `rtl8852ae-firmware` package |
| `r15-8852ae-efuse.bin` (in rootfs) | `1,536` | `635c85133de77d71e0b48386ef862cc93afa89b89ef0698da655132463740b45` | `RFE=50`, `xcap=0x2c`, `ther=32/28` (unit-specific) |
| `r15-8192fe-cal.bin` (in rootfs) | `124` | `ca3cbdc975cc712ac58c441c1d292368565f2bd0d876b1b5f8974b3a269d27ce` | `R15C` v1 `RFE=3` `crc32=0xf6871df5` (unit-specific) |

## 4. On-Device Qualification Scripts ([automation/](automation/README.md))

- [automation/r15-datapath-qualify.sh](automation/r15-datapath-qualify.sh) — Checks exact radio bindings, runs bounded 2.4 GHz warm reload and HT20 cycling (optional coexistence-respecting HT40), and measures router-endpoint traffic. See the [qualification runbook](automation/README.md#on-device-data-path-qualification) for prerequisites.
- [automation/g6-benchmark.sh](automation/g6-benchmark.sh) — LAN/WAN/WireGuard/SQM `iperf3` + ping-under-load runner.
- [automation/g8-soak-sampler.sh](automation/g8-soak-sampler.sh) — Bounded soak sampling on verified tmpfs or a network mount, with a [peer-side continuity checker](automation/r15-soak-verify.py).
- [automation/profiles/](automation/profiles/router-dhcp-ipv6.uci) & [automation/usteer-roaming.uci](automation/usteer-roaming.uci) — Reviewed G7 role & G4 FT-SAE/usteer templates.


### R15 boot defaults

R15 images no longer add `wwan`/`wwan6` to a firewall zone or force packet
steering at first boot. Use explicit role configuration for uplinks.
Existing saved UCI settings are not migrated. Only the R15 DTB requests
panic-on-oops and a three-second panic reboot; the remaining Realtek target
configuration enables pstore support but does not impose the R15 panic policy.
The early LED differences are gated on the exact R15 Device Tree compatible.
