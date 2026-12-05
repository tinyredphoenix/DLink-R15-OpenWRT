# Native OpenWrt for D-Link R15 A1 (`dlink,r15-a1`)

**Unofficial community port · OpenWrt `realtek/rtl960x` · Linux `6.18.64` · Clean-room & from-scratch hardware drivers**

A native OpenWrt and Linux `6.18.64` port for the **D-Link EAGLE PRO AI R15 (Hardware Revision A1)** built on the Realtek `RTL9607C` / `RTL8198D` SoC.

Maintainer: [**tinyredphoenix**](https://github.com/tinyredphoenix)

> [!CAUTION]
> **Unofficial Firmware & No Liability Disclaimer**
> - This is an **unofficial community port**, not an official OpenWrt or D-Link release.
> - It is provided **as-is, without any warranty**. Flashing firmware carries real risk of permanent device bricking, data loss, voided warranty, or service outage. **You assume full responsibility** — the maintainer and contributors are **not liable** for any damage to your hardware.
> - **Never** upload these OpenWrt `.bin` files directly into the D-Link OEM Web UI (`Management > Upgrade`) or the D-Link U-Boot `/upg` recovery page. Follow the exact [OEM-to-OpenWrt Install Guide](INSTALL-GUIDE.md) and take complete local partition backups first.
> - **Wi-Fi starts disabled by default** on first boot and after factory resets. See [Enabling Wi-Fi & Persistence](INSTALL-GUIDE.md#step-5-enable-wi-fi--make-everything-persistent-across-reboots).

---

## Why From-Scratch Drivers (Zero OEM Drivers Used)

D-Link's stock firmware runs an aging vendor Linux `4.4.140` kernel with proprietary binary `.ko` drivers that cannot run on modern OpenWrt (`6.18.64`) and lack modern capabilities (`WPA3-SAE`, modern `mac80211`/multi-VIF, upstream DSA Ethernet switching, `SQM/CAKE`, `firewall4`, 4-address WDS interoperability, modern packages, and security updates).

**None of the OEM `.ko` drivers are reused here.** We studied vendor reference behavior and hardware documentation to learn how the silicon initializes, and wrote or integrated the Linux `6.18.64` drivers and board support from scratch:

| Component | Source in Repo | What We Built |
| --- | --- | --- |
| **`rtl8192fe` (2.4 GHz `10ec:818c`)** | [`openwrt-overlay/rtl8192fe/`](openwrt-overlay/rtl8192fe/README.md) | Complete native Linux `6.18.64` / `mac80211` PCIe Wi-Fi driver written from scratch (32-bit `TXBD`/`RXBD` DMA, `InitPON8192FE`, 2T2R IQK/LCK, RFE3 thermal tracking, `IN`/`ETSI` TXAGC limits, `WPA2`/`WPA3-SAE`, `HT20`/`HT40`, multi-VIF `AP+STA` & `4addr` WDS). |
| **`rtw89` NVMEM eFuse (5 GHz `RTL8852AE`)** | [`openwrt-overlay/efuse-nvmem/`](openwrt-overlay/efuse-nvmem/r15_efuse_nvmem.c), [`openwrt-overlay/patches/`](openwrt-overlay/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch) | Upstream `rtw89` wired with custom R15 NVMEM eFuse overlay loading, factory calibration bounds validation, and MIPS32 big-endian fixes. |
| **`r15-calibration`** | [`stage2-cal/`](stage2-cal/prepare_r15_calibration.py), [`0002` patch](openwrt-overlay/g6-draft/0002-realtek-dlink-r15-a1-g6-squashfs-sysupgrade.patch) | Reads each router's own untouched `ubi_Config` (`config_hs.xml`) read-only on first boot / reset to generate `r15-8852ae-efuse.bin` (`1536` B) and `r15-8192fe-cal.bin` (`124` B). Zero private calibration blobs or MACs are shipped. |
| **`rtl960x-gmac` & Board Port** | [`0001` GMAC patch](openwrt-overlay/g6-draft/0001-net-ethernet-rtl960x_gmac-add-tx-csum-and-sg.patch), [`openwrt-target.patch`](openwrt-overlay/openwrt-target.patch), [`rtl8198d_dlink_r15-a1.dts`](openwrt-overlay/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts) | Native `dlink,r15-a1` DTS, GMAC TX checksum/SG & small-frame erratum fixes, safe attach-only Bank-0 `sysupgrade`, 10s WPS `preinit` failsafe, `ramoops` crash archiving (`r15-crashlog`), `r15-logger`, and front-panel LEDs. |

---

## Native OpenWrt Support, Verified Results & Known Limitations

Standard native OpenWrt workflows are supported (`sysupgrade`, **LuCI** web interface, `uci`, `firewall4`/`nftables`, `dnsmasq`, `SQM/CAKE`, `WireGuard`, IPv4/IPv6 routing, AP/Repeater modes, and package installation). However, **not every feature or ISP configuration has been exhaustively tested**, so you may run into rough edges depending on your topology.

### Verified Bench Tests (Logged in [`evidence/`](evidence/README.md))
- **Full OEM-to-OpenWrt migration (`b28a1283` bridge → `ffdc7fdbf30f` permanent SquashFS)**: Tested end-to-end on real R15 A1 hardware starting from OEM `1.06.10` ([verification report](evidence/verification/OEM-TO-OPENWRT-VERIFICATION.md)).
- **Resilience & recovery**: Cold power-cycles, `firstboot -y`, physical Reset button (6–8s) factory reset, 10s WPS `preinit` failsafe (`br-preinit` SSH at `192.168.1.1`), automatic calibration regeneration (`124` B + `1536` B), and `0` bad UBI PEBs.
- **56-Test Stress Suite & Priorities 1–5** ([test report](evidence/verification/56-TEST-STRESS-REPORT.md)): CPU/memory stress, UBI churn, wired LAN RFC 2544-style frame sweeps & `iperf3`, DNS/DHCP burst (`200/200` concurrent queries), conntrack, firewall4 NAT, 5 GHz concurrent `AP+STA` routing, `wifi reload` resilience, and `0` PCIe AER / kernel errors ([kernel & log audit](evidence/verification/KERNEL-AND-LOG-AUDIT.md)).
- **`ffdc7fdbf30f` Candidate Fixes Verified**: `r15-logger` / `r15-crashlog` `stat` dependency resolved (`0` crashes, `0` `dmesg`/`logread` errors), and 2.4 GHz AP client join + WPA2 + DHCP + internet traffic verified with `/etc/modules.d/99-rtl8192fe-ack`.

### Maintainer-Reported Extended Operating Modes
Tested in day-to-day usage by the project maintainer (including reported multi-day / 7-day stability in practical home/repeater operation without errors; note that multi-day unattended logs are maintainer-reported rather than archived as continuous 7-day captures in [`evidence/`](evidence/README.md)):
- **Native OpenWrt downstream router / AP** (dual-band routing, NAT, LuCI, firewall4)
- **Wireless repeater mode** (wireless upstream STA + downstream dual-band AP / WDS)
- **Wired repeater / AP mode** (Ethernet upstream backhaul bridged to local LAN + Wi-Fi APs)
- **On-router adblocking** (DNS-based adblock filtering)

### Current Limitations (Read Before Flashing)
- **Wi-Fi starts disabled on fresh install / factory reset**: OpenWrt disables radio interfaces by default (`option disabled '1'`). You must enable Wi-Fi and configure SSID/security in LuCI or UCI and commit the config so it persists across reboots.
- **2.4 GHz `rtl8192fe` persistent module option on `ffdc7fdbf30f`**: `bench_mgmt_ack_on_reclaim` defaults to `N` at boot. Without writing `/etc/modules.d/99-rtl8192fe-ack`, 2.4 GHz AP clients will fail authentication (`did not acknowledge authentication response`). Wait for a native C2H TX-report fix or persist this one-line option as shown in the install guide.
- **Untested / partially tested areas**: ISP-specific PPPoE + 802.1Q VLAN WAN combinations, full 1 Gbps multi-client NAT throughput benchmarks, conducted RF regulatory emissions measurements, OEM vs OpenWrt MAC offset parity (`ODM+0/+1/+2`), and `2.4 GHz` 40 MHz STA mode.
- **OEM UI / `/upg` rejects OpenWrt `.bin` directly**: Initial installation requires the two-step Telnet → `initramfs` bridge → `sysupgrade` flow from OEM `1.06.10`. Last-resort D-Link `/upg` unbricking requires a decrypted OEM `HB` recovery stream (instructions and [`tools/prepare-oem-recovery.py`](tools/prepare-oem-recovery.py) included).

---

## Community & AI-Agent Contribution Architecture

This repository is structured as an open, **community-driven, AI-agent-friendly firmware project** where anyone — human developers or contributors directing AI coding agents — can diagnose issues, build fixes, and contribute improvements without maintainer credentials:

```
  1. User hits a bug / missing feature
       │
       ▼
  2. Opens a GitHub Issue (.github/ISSUE_TEMPLATE/) with sanitized logs
       │
       ▼
  3. Contributor (or their AI Agent) reads:
       Issue #N + AGENTS.md + CONTRIBUTING.md + docs/ + evidence/
       │
       ▼
  4. Forks repo → makes smallest scoped fix → runs offline CI tests (`tests/`)
       │
       ▼
  5. Opens PR → `community-candidate` (code) or `main` (docs)
       │
       ├─► Automated CI (`ci.yml`): lint, patch check, secret/leak scan, host fixtures
       │
       ▼
  6. Authorized maintainers review & merge to `community-candidate`
       │
       ├─► Candidate Workflow builds verified `squashfs-sysupgrade.bin` + `CANDIDATE.json`
       │
       ▼
  7. Community hardware testers verify exact SHA-256 on real R15 A1 & post evidence → Release
```

**Point your AI coding agent at any open issue using this prompt:**
```text
Read GitHub Issue #NUMBER along with AGENTS.md, CONTRIBUTING.md, docs/COMMUNITY-RELEASE.md, and evidence/README.md in tinyredphoenix/DLink-R15-OpenWRT. Work in my fork, implement the smallest defensible fix for the issue, run all offline checks in tests/ and CI hygiene checks, verify zero secrets/MACs/absolute paths are introduced, and open a pull request targeting `community-candidate` (for firmware/driver/script changes) or `main` (for documentation changes) referencing #NUMBER. Report hardware testing as NOT RUN unless verified on real hardware with exact image SHA-256.
```

---

## Repository Map: Codebase, Images & Evidence

| Directory | Contents |
| --- | --- |
| **[`INSTALL-GUIDE.md`](INSTALL-GUIDE.md)** | Complete **For Humans** & **For AI Assistants** guide: getting to OEM `1.06.10`, full backups + `Key.firmware`, Stage-1 `initramfs` bridge, SSH flashing `ffdc7fdbf30f`, enabling/persisting Wi-Fi & 2.4 GHz ACK, and last-resort OEM decryption for `/upg`. |
| **[`releases/`](releases/README.md)** | Both release binaries tracked directly in-repo and mirrored in GitHub Releases:<br>• Initial Stage-1 bridge: [`releases/r15-a1/precheckv36/`](releases/r15-a1/precheckv36/README.md) (`initramfs-kernel.bin`, `b28a1283`)<br>• Latest verified build: [`releases/r15-a1/ffdc7fdbf30f/`](releases/r15-a1/ffdc7fdbf30f/README.md) (`squashfs-sysupgrade.bin`, `19803ea9...`) |
| **[`openwrt-overlay/`](openwrt-overlay/rtl8192fe/README.md)** | Complete port codebase: `rtl8192fe` driver, `efuse-nvmem`, `rtw89` patches, `rtl960x_gmac` CSUM/SG patch, R15 DTS, `sysupgrade`/preinit/LEDs/logger scripts, and reproducible build scripts. |
| **[`stage2-cal/`](stage2-cal/prepare_r15_calibration.py)** & **[`tools/`](tools/prepare-oem-recovery.py)** | On-router `ubi_Config` calibration extractors (`124` B / `1536` B) and the offline OEM `.bin` → `/upg` `HB` recovery decryption helper (`prepare-oem-recovery.py`). |
| **[`evidence/`](evidence/README.md)** | Dedicated folder for verification reports ([`verification/`](evidence/verification/56-TEST-STRESS-REPORT.md)), sanitized `dmesg`/`logread`/`telnet` captures ([`logs/`](evidence/logs/openwrt-postflash-dmesg.txt)), and GPL compliance & vendor structural audit docs ([`gpl/`](evidence/gpl/README.md)). |
| **[`tests/`](tests/r15-release-gates.py)** & **[`.github/`](.github/workflows/ci.yml)** | Offline host regression suite, CI leak/link/checksum enforcement, issue/PR templates, and community candidate build pipeline. |
| **[`docs/`](docs/STATUS.md)** | Deep-dive technical docs: [STATUS](docs/STATUS.md), [HARDWARE](docs/HARDWARE.md), [NETWORK-ROLES](docs/NETWORK-ROLES.md), [RECOVERY](docs/RECOVERY.md), [CALIBRATION](docs/CALIBRATION.md), [COMMUNITY-RELEASE](docs/COMMUNITY-RELEASE.md), [SOURCE-AND-LICENSES](docs/SOURCE-AND-LICENSES.md). |
