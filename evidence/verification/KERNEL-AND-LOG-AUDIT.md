# D-Link R15 A1 (`R15-A1-Bench`) — Post-Stress Kernel & System Log Report

- **Captured UTC**: `2026-12-04T19:19:45Z` (immediately after the 56-test stress suite)
- **Full Sanitized Logs**:
  - [post-stress-dmesg.txt](../logs/post-stress-dmesg.txt)
  - [post-stress-logread.txt](../logs/post-stress-logread.txt)
- **Privacy**: All MAC addresses, credentials, SSIDs/keys, and private calibration contents are omitted.

---

## 1. Kernel (`dmesg`) Summary — Clean Under Load
- **New errors during 56-test stress suite**: **`0`** (zero oops, zero panics, zero OOM, zero PCIe AER errors, zero UBI/UBIFS errors, zero `eth0`/`lan1` drops).
- **Benign / expected boot-time lines**:
  - `rtw89_8852ae 0000:00:01.0: Direct firmware load for rtw89/rtw8852a_fw-1.bin failed with error -2` → expected fallback to `rtw89/rtw8852a_fw.bin`.
  - `check access for rdinit=/init failed: -2, ignoring` → expected for SquashFS `ubiblock0_2` root.
  - `gpio_button_hotplug: loading out-of-tree module taints kernel.` → standard OpenWrt out-of-tree button driver.
  - `rtl8192fe 0001:00:01.0: stopped irq=...` → recorded during earlier `wifi reload` restarts prior to the stress suite (`tag_err=0`).
- **Pstore (`/sys/fs/pstore/`)**: Only `console-ramoops-0` (`25,219` B) present; zero `dmesg-ramoops-*` crash dumps.

---

## 2. Userspace (`logread`) & Driver Anomalies Observed

1. **`rtl8192fe` 2.4 GHz AP Auth-Response Reporting Bug (Blocking 2.4 GHz Client Auth)**:
   - **Log**: `daemon.notice hostapd: phy0-ap0: STA [MAC_OMITTED] IEEE 802.11: did not acknowledge authentication response`
   - **Confirmed on air**: Separate `mon2g` capture (`19:14:16 UTC`) proved `AUTH_RESP AP->STA`, client `ACK->AP`, `ASSOC_REQ`, and `ASSOC_RESP` all went over the air, while `hostapd` aborted auth.
   - **Root cause**: `openwrt-overlay/rtl8192fe/dma.c:969-970` calls `ieee80211_free_txskb(priv->hw, skb)` instead of `ieee80211_tx_status_irqsafe()` with `IEEE80211_TX_STAT_ACK` (or `IEEE80211_TX_STAT_NOACK_TRANSMITTED`).

2. **`r15-logger` & `r15-crashlog` Crash Loop (`stat: not found`)**:
   - **Log**: `daemon.err r15-logger[...]: /usr/sbin/r15-logger: line 18: stat: not found` → `procd: Instance r15-logger::telemetry s in a crash loop 6 crashes` (same for `::ring` and `S13r15-crashlog`).
   - **Root cause**: `/lib/r15-log-common.sh` line 18 uses `stat`, which is not compiled into BusyBox in this build.

3. **Transient `radio1` Teardown Permissions (`wpa_supplicant` / `hostapd` / `netifd`)**:
   - **Log** (at `19:11:55` and `19:13:44` when toggling `radio1` for `mon2g`):
     - `daemon.err wpa_supplicant[1822]: rmdir[ctrl_interface=/var/run/wpa_supplicant]: Permission denied`
     - `daemon.err hostapd: rmdir[ctrl_interface=/var/run/hostapd]: Permission denied`
     - `daemon.notice netifd: wwan (...): Command failed: ubus call network.interface notify_proto ... (Permission denied)`
   - **Impact**: Non-fatal (interface still tore down and restored cleanly), caused by jailed `wpad` permissions on `/var/run`.

4. **`r15-irq-affinity` Transient Notice & `amber:wan` LED Behavior**:
   - **Log**: `user.notice r15-irq-affinity: eth0 IRQ 24: failed to request CPU 1` / `rtl8192fe IRQ 27: failed to request CPU 3` during interface transitions; `/proc/interrupts` confirmed IRQs settled cleanly on CPUs `1`, `2`, and `3`.
   - **LED**: `amber:wan` blinks while `network.wan` (`dhcp`) has no wired cable even when wireless `wwan` is up.

- **Stress-Suite Edge Observations (Non-Errors)**:
  - `T27`: `64 B` UDP burst (`20M` target) capped at `8.07 Mbps` (~15.7k PPS CPU/USB-NIC limit).
  - `T47`: `Dropbear` 8-way simultaneous SSH burst succeeded `5/8` (concurrent session/unauth cap).
  - `T36`: `1472 B` `DF=1` ICMP to `1.1.1.1` dropped due to upstream `<1500` MTU; normal NAT traffic with MSS clamping passed (`41.98 Mbps`).

---

## 3. Update After Flashing `ffdc7fdbf30f` (`2026-12-05T14:48:42Z`)
- **`r15-logger` / `stat: not found` crash loop**: **RESOLVED** (`/bin/stat` present, `0` `stat: not found` or `procd` crash-loop entries).
- **`rtl8192fe` 2.4 GHz AP auth**: **RESOLVED when `bench_mgmt_ack_on_reclaim=Y`** (`tx_bench_assumed_ack: 2`, client joined `R15-Test-2G` with `192.168.10.214` and internet); still defaults to `N` at boot.
- **Remaining minor notices**: `r15-irq-affinity` logs `rtl8192fe IRQ 27: failed to request CPU 3` once during early boot before settling cleanly (`CPU 1/2/3`).
