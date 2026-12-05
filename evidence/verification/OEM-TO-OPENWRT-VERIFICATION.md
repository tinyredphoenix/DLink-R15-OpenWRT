# D-Link R15 A1 (`R15-A1-Bench`) — Generic Public OpenWrt `6.18.64` Verification Report

- **Date (UTC)**: `2026-12-04T18:37:20Z` – `2026-12-04T18:49:09Z`
- **Build Directory**: `releases/r15-a1/precheckv36`
  - `overlay_git`: `b28a1283cb20a9184fe4e5c07c61f38b5e5133bd` (`allow_dirty=0`, `allow_uncalibrated=1`, `public_mode=squashfs`)
  - `openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin`: `5,329,138` B (`< 6 MiB`), SHA-256 `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36`
  - `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin`: `9,543,937` B, SHA-256 `f609e51493ace8bae6d0c930ac506fc68dcda813f2543345e5013e07653ff03b`
- **Privacy**: All credentials, MAC addresses, SSIDs, and calibration contents are omitted.

---

## 1. Install Path Executed (`OEM 1.06.10` → Permanent Bank-0 OpenWrt)
1. **Pre-flash stock baseline**: [R15-A1-Bench-stock-baseline.md](STOCK-OEM-1.06.10-BASELINE.md) (`sw_commit=0`, `sw_active=0`, `sw_tryactive=2`, OEM booted from Bank 0 `ubi_r0`).
2. **Stage 1 (`initramfs` hop into unmounted Bank 1)**:
   - Downloaded `openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin` (`5,329,138` B) over wired `en6` to `/tmp/initramfs.bin`.
   - Flashed `/dev/ubi0_3` (`ubi_k1`) via `ubiupdatevol`; readback MD5 matched host MD5 (`46f93d0e734805c710be96c02fb6fe18`).
   - Armed `fw_setenv sw_tryactive 1` (leaving `sw_commit=0`) and rebooted into OpenWrt `6.18.64` `initramfs` (`mtd5` `ubi_device` flags `0x400`, `/etc/fw_env.config` present).
3. **Stage 2 (Permanent Bank-0 SquashFS flash)**:
   - Transferred `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` (`9,543,937` B) to `/tmp/sysupgrade.bin`, verified SHA-256 (`f609e51493ace8bae6d0c930ac506fc68dcda813f2543345e5013e07653ff03b`), and passed `sysupgrade -T` (`PREFLIGHT_OK`).
   - Ran `sysupgrade -n /tmp/sysupgrade.bin`, booting permanently into Bank 0 (`sw_commit=0`, `sw_active=0`, `sw_tryactive=2`, `root=/dev/ubiblock0_2`).

---

## 2. Post-Flash Verification Results
- **Wired DHCP (`en6`)**: Switched `USB 10/100 LAN` (`en6`) back to DHCP; automatically obtained `192.168.1.122/24` (`server_identifier: 192.168.1.1`, `router: 192.168.1.1`, `domain_name: lan`) in ~6 seconds.
- **Filesystems & UBI (`ubi0`)**:
  - `/dev/root` (`squashfs ro`) at `/rom`, `/dev/ubi0_0` (`rootfs_data` `329` LEBs / `41,775,104` B `rw`) at `/overlay`, `overlayfs:/overlay` at `/`.
  - `ubi0`: `8` volumes, `0` bad PEBs, `0` corrupted PEBs; `ubi_k0` (`28` LEBs), `ubi_r0` (`48` LEBs), and preserved `ubi_k1`/`ubi_r1`/`ubi_Config`/`ubi_mydlink`/`ubi_app`.
- **On-Router Self-Calibration & Radios**:
  - `ubi0:5` (`ubi_Config`) mounted read-only at boot, extracted `/lib/firmware/rtlwifi/r15-8192fe-cal.bin` (`124` B) and `/lib/firmware/rtw89/r15-8852ae-efuse.bin` (`1,536` B), and unmounted cleanly.
  - `r15-efuse-nvmem` registered `1536-byte NVMEM`, `rtw89_8852ae` applied calibration (`RFE: 50`, `TSSI coverage A=14/14 B=13/14`), and `rtl8192fe` registered cleanly (`iw phy` shows 2.4 GHz + 5 GHz bands).
- **Reset Persistence (`firstboot -y && reboot`, `2026-12-04T18:49:09Z`)**:
  - Created `/etc/r15-reset-test-marker`, ran `firstboot -y && reboot`.
  - At `t=91s`, `en6` automatically obtained `192.168.1.122` via DHCP, `/etc/r15-reset-test-marker` was confirmed wiped (`MARKER_WIPED`), `sw_commit=0` / `sw_active=0` / `sw_tryactive=2` remained on Bank-0 SquashFS (`root=/dev/ubiblock0_2`), and both calibration files (`124` B + `1,536` B) regenerated automatically from `ubi_Config` with both radios registering cleanly.

---

## 3. Kernel & System Log Audit
Full sanitized logs:
- [openwrt-postflash-dmesg.txt](../logs/openwrt-postflash-dmesg.txt) (`335` lines)
- [openwrt-postflash-logread.txt](../logs/openwrt-postflash-logread.txt) (`529` lines)

### Findings
1. **Kernel (`dmesg`) — Clean**:
   - `0` UBI bad/corrupted PEBs, `0` PCIe AER errors, `0` kernel oops/panics.
   - `rtw89_8852ae` logs `Direct firmware load for rtw89/rtw8852a_fw-1.bin failed with error -2` before falling back to `rtw89/rtw8852a_fw.bin` (normal upstream `rtw89` probe behavior).
   - `No 'frequency' property in DT, using default.` (benign `kern.err` at boot).
2. **Userspace (`logread`) — Issues Found (Non-Blocking for Boot/Wi-Fi, Fix Before Public Release)**:
   - **`r15-logger` & `r15-crashlog` crash loop (`stat: not found`)**: `/lib/r15-log-common.sh` (line 18) invokes `stat`, which is missing from BusyBox in this build. `r15-logger::telemetry` and `r15-logger::ring` hit `procd` crash loop (`6 crashes`), and `S13r15-crashlog` failed to initialize `/tmp/r15-logs`. Fix: enable `CONFIG_BUSYBOX_CONFIG_STAT=y` or replace `stat` with POSIX `ls -ld` / `test -O` in `r15-log-common.sh`.
   - **`r15-irq-affinity` notice**: `eth0 IRQ 24: failed to request CPU 1` (non-fatal `user.notice`).

---

## 4. Physical Hardware Tests (Cold Boot, Failsafe, Reset Button)
- **Cold Power-Cycle (`2026-12-04T18:51:05Z`) — PASS**: Physical power-off/on booted Bank-0 OpenWrt `6.18.64` (`sw_commit=0`, `sw_active=0`, `sw_tryactive=2`, `root=/dev/ubiblock0_2`), assigned `192.168.1.122` via DHCP on `en6`, and loaded both calibrated radios (`124` B + `1,536` B, `TSSI coverage A=14/14 B=13/14`).
- **OpenWrt Preinit Failsafe Mode (`2026-12-04T18:54:10Z`) — PASS**: Pressing physical **WPS** during the ~10s blinking-amber `preinit` window entered OpenWrt failsafe (`192.168.1.1` SSH, `/tmp/.failsafe` present, `/tmp/failsafe-lan-status.txt` `setup:ready` / `joined: lan1 lan2 lan3` / `failed: none`, `ubi0:rootfs_data` mounted `ro` at `/tmp/rootfs_data_ro`).
- **Physical Reset Button (`2026-12-04T18:58:11Z`) — PASS**: Holding physical **Reset** for ~6–8 seconds while booted triggered `/etc/rc.button/reset` (`factoryreset -y && reboot`), wiped `/etc/r15-reset-test-marker` (`MARKER_WIPED`), rebooted cleanly into Bank-0 OpenWrt (`sw_commit=0`), assigned `192.168.1.122` via DHCP on `en6`, and regenerated both radio calibration files (`124` B + `1,536` B) from `ubi_Config`.
- **D-Link Bootloader Recovery (`mtd0` `/upg`)**: Untouched and preserved (`mtd0` read-only). Holding Reset **at power-on** enters D-Link U-Boot `uIP/0.9` at `http://192.168.0.1/upg` (which does not alter flash unless an `MH01` stock recovery image is uploaded).

---

## 5. Driver Health & Live Dual-Band AP+STA Audit (`2026-12-04T19:09:30Z`)
- **Live Uplink & AP Test**:
  - `br-lan` moved to `192.168.10.1/24` (avoiding overlap with upstream `192.168.1.0/24`); Mac `en6` received `192.168.10.122/24` via DHCP.
  - `phy1-sta0` (`wwan`) associated to `[UPSTREAM_SSID]` (ch 36 `HE80`, `-48 dBm`, `720.6 MBit/s` TX / `360.3 MBit/s` RX), leased `192.168.1.105/24`, and passed end-to-end `ping -c 3 1.1.1.1` from both `R15-A1-Bench` (`20.196 ms` avg) and Mac `en6` (`20.990 ms` avg, `0%` loss).
  - `phy1-ap0` (`R15-Test-5G`, ch 36 `HE80`) completed 4-way handshake and leased `192.168.10.239` to the test client.
- **Per-Driver Status**:
  - **`rtw89_8852ae` (5 GHz)**: Healthy (`0` PCIe AER, `0` errors, `0` drops across `31,597` RX / `16,829` TX packets on `phy1-sta0` and `36,613` RX / `29,952` TX packets on `phy1-ap0`; IRQ 26 on CPU2).
  - **`rtl960x-gmac` / DSA (`eth0`, `lan1`)**: Healthy (`0` errors, `0` drops on `eth0` and `lan1`; IRQ 24 on CPU1).
  - **`r15-efuse-nvmem` & `ubi`/`ubiblock`**: Healthy (`0` bad/corrupted PEBs; calibration regenerated across `firstboot` and physical Reset).
  - **`rtl8192fe` (2.4 GHz) — BUG CONFIRMED ON AIR**: `cal_loaded: 1`, `iqk_ok: 1`, `bcn_ok: 1696`, `bcn_err: 0`, IRQ 27 on CPU3, no AER/stall — **but** client auth on `phy0-ap0` (`R15-Test-2G`) failed with `hostapd: IEEE 802.11: did not acknowledge authentication response`. Verified with a `mon2g` (`phy1`, ch 6 `2437 MHz`) capture (`539` frames, `119,905` B) at `19:14:16 UTC` (`1796411656.771`–`.779`): `AUTH_REQ STA->AP`, `AUTH_RESP AP->STA`, client `ACK->AP`, `ASSOC_REQ`, and `ASSOC_RESP` + `ACK->AP` all appeared on air while `hostapd` simultaneously logged `did not acknowledge authentication response`. Root cause in `openwrt-overlay/rtl8192fe/dma.c:969-970`: `rtl92fe_tx_reclaim_ring()` calls `ieee80211_free_txskb(priv->hw, skb)` instead of `ieee80211_tx_status_irqsafe()` with `IEEE80211_TX_STAT_ACK` (or `IEEE80211_TX_STAT_NOACK_TRANSMITTED`), causing `mac80211` to report `ACK=false` to `hostapd` and abort the handshake.
  - **Userspace / LEDs**: `r15-logger` and `r15-crashlog` hit `stat: not found` in `/lib/r15-log-common.sh:18` (BusyBox lacks `stat`, causing `r15-logger` crash loop); `amber:wan` blinks while `network.wan` (`dhcp`) has no wired cable even when `wwan` is up.
