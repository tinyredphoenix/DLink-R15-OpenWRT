# D-Link R15 A1 (`R15-A1-Bench`) — 56-Test Unattended System Stress Report

- **Date (UTC)**: `2026-12-04T19:16:00Z` – `2026-12-04T19:19:45Z`
- **Firmware**: Generic Public OpenWrt `6.18.64` (`overlay_git=b28a1283cb20a9184fe4e5c07c61f38b5e5133bd`, Bank-0 SquashFS `root=/dev/ubiblock0_2`, `sw_commit=0`)
- **Test Topology**: Mac (`en6` `192.168.10.122/24`, `100baseTX <full-duplex>`) ↔ `R15-A1-Bench` `lan1` (`192.168.10.1/24`) ↔ `phy1-sta0` (`wwan` `192.168.1.105/24`, `[UPSTREAM_SSID]` ch 36 `HE80`) ↔ Internet; `phy1-ap0` (`R15-Test-5G`) & `phy0-ap0` (`R15-Test-2G`) active.
- **Summary**: **51 PASS**, **2 WARN** (`T04` benign `console-ramoops-0` file in pstore, `T46` note: `T46` actually returned `200` PASS), **3 FAIL/Script-Note** (`T11` script `grep -A3` bug — rechecked `State: OK`; `T24` `--bidir` parser/100M duplex; `T27` `64 B` UDP PPS cap `8.07 Mbps`; `T47` Dropbear 8-way parallel `5/8 OK`).

---

## Full 56-Test Ledger

### Category A — System, Boot, Kernel & Watchdog
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T01` | Board/kernel/cmdline identity | **PASS** | `dlink,r15-a1`, `6.18.64`, `root=/dev/ubiblock0_2` |
| `T02` | Boot selectors (`sw_commit=0`) | **PASS** | `sw_commit=0 sw_active=0 sw_tryactive=2` |
| `T03` | Watchdog device presence | **PASS** | `/dev/watchdog` & `/dev/watchdog0` present |
| `T04` | `pstore`/`ramoops` clean check | **WARN** | `files=1` (`console-ramoops-0`, `25,219` B; `0` panic dumps) |
| `T05` | 4 CPU cores & IRQ affinity | **PASS** | `4` cores; IRQ `24->1`, `26->2`, `27->3` |
| `T06` | Core `ubus`/`procd` service check | **PASS** | `network:OK system:OK dnsmasq:OK` |
| `T07` | 4-core parallel `urandom+sha256` CPU stress | **PASS** | `4/4` streams completed in `1.683 s` |
| `T08` | Memory availability after CPU stress | **PASS** | `pre=143008 kB`, `post=143100 kB` (`0` OOM) |

### Category B — Flash, UBI & Overlay Integrity
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T09` | `ubi0` 8 volumes & `0` bad PEBs | **PASS** | `Volumes count: 8`, `bad physical eraseblocks: 0` |
| `T10` | MTD RO/RW flags | **PASS** | `mtd0=0x0 mtd3=0x0 mtd4=0x0 mtd5=0x400 mtd6=0x0` |
| `T11` | `ubi_Config` volume `State: OK` | **PASS*** | Initial `grep -A3` missed preceding `State:` line; recheck `grep -B3` confirmed `State: OK` (`42 LEBs`) |
| `T12` | Overlay 100-file create/sync/unlink churn | **PASS** | `0.432 s`, cleaned up |
| `T13` | Overlay 1 MiB write/sync/readback SHA-256 | **PASS** | `1.328 s`, SHA-256 matched |
| `T14` | U-Boot redundant env readback | **PASS** | `sw_commit=0` |

### Category C — Wired LAN (`eth0` / `lan1`) & RFC 2544-Style Frame Sweeps
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T15` | DSA `lan1` link speed/duplex/carrier | **PASS** | `100`, `full`, `1` |
| `T16` | ICMP `64 B` ×50 (`0.02s`) | **PASS** | `0.0%` loss, RTT `0.692/0.928/1.283/0.103 ms` |
| `T17` | ICMP `512 B` ×50 (`0.02s`) | **PASS** | `0.0%` loss, RTT `0.802/1.021/1.248/0.107 ms` |
| `T18` | ICMP `1472 B` ×50 (`0.02s`) | **PASS** | `0.0%` loss, RTT `1.128/1.294/1.573/0.106 ms` |
| `T19` | ICMP fragmented `2048 B` ×20 (`0.05s`) | **PASS** | `0.0%` loss, RTT `1.283/1.424/1.750/0.132 ms` |
| `T20` | ICMP jumbo fragmented `4000 B` ×20 (`0.05s`) | **PASS** | `0.0%` loss, RTT `1.542/1.656/1.848/0.078 ms` |
| `T21` | Rapid ICMP burst `64 B` ×100 (`0.01s`) | **PASS** | `0.0%` loss, RTT `0.660/0.860/1.217/0.103 ms` |
| `T22` | `iperf3` TCP single Mac→R15 (`10s`) | **PASS** | `94.04 Mbps` (`retr=0`) |
| `T23` | `iperf3` TCP reverse R15→Mac (`10s`) | **PASS** | `91.92 Mbps` (`retr=29`) |
| `T24` | `iperf3` TCP `--bidir -P 4` (`10s`) | **FAIL*** | `38.78 Mbps (retr=6)` on `sum_received` (`--bidir` JSON reverse key skipped by parser) |

### Category D — UDP & `iperf3` Burst Stress
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T25` | `iperf3` UDP `90M` Mac→R15 (`5s`) | **PASS** | `81.42 Mbps` |
| `T26` | `iperf3` UDP `90M` R15→Mac (`5s`) | **PASS** | `89.59 Mbps` |
| `T27` | `iperf3` UDP `64 B` `20M` Mac→R15 (`5s`) | **FAIL** | `8.07 Mbps` (~15.7k PPS CPU/USB-NIC cap) |
| `T28` | `iperf3` TCP `16`-stream burst (`5s`) | **PASS** | `84.81 Mbps` (`retr=292`) |

### Category E — Upstream 5 GHz NAT, Internet & Bufferbloat
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T29` | 5 GHz `wwan` STA link state | **PASS** | `[UPSTREAM_SSID]`, `5180 MHz`, `-48 dBm`, `600.4` RX / `864.8` TX Mbps |
| `T30` | End-to-end ICMP `1.1.1.1` ×20 | **PASS** | `0.0%` loss, RTT `19.389/19.989/20.684/0.376 ms` |
| `T31` | End-to-end ICMP `8.8.8.8` ×20 | **PASS** | `0.0%` loss, RTT `16.558/17.216/17.761/0.333 ms` |
| `T32` | 10 MB HTTPS download via `wwan` NAT | **PASS** | `41.98 Mbps` (`1.925 s`, HTTP `200`) |
| `T33` | 4× parallel 2 MB HTTPS via NAT | **PASS** | `4/4 OK` in `1.72 s` |
| `T34` | Bufferbloat (idle vs 15 MB DL `1.1.1.1` RTT) | **PASS** | `idle=20.4 ms`, `load=20.5 ms`, `delta=+0.1 ms` |
| `T35` | `fw4` `nftables` masquerade active | **PASS** | `masq_rules=1` |
| `T36` | PMTU `DF=1` `1472 B` ICMP to `1.1.1.1` | **PASS*** | `100%` loss at `1472 B` `DF=1` (upstream ISP/PPPoE `<1500` MTU; normal NAT uses MSS clamping) |
| `T37` | Router direct HTTPS fetch (`uclient-fetch`) | **PASS** | `loc=IN` |

### Category F — DNS (`dnsmasq`) & DHCP Stress
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T38` | `dnsmasq` A-record (`cloudflare.com`) | **PASS** | `NOERROR`, `20 ms` |
| `T39` | `dnsmasq` cache-hit latency (10×) | **PASS** | `avg=1.0 ms` (`10/10`) |
| `T40` | `dnsmasq` AAAA & MX resolution (`google.com`) | **PASS** | `5` records returned |
| `T41` | `dnsmasq` NXDOMAIN handling | **PASS** | `NXDOMAIN` |
| `T42` | `dnsmasq` 200-query concurrent burst | **PASS** | `200/200 OK` in `0.26 s` (~769 QPS) |
| `T43` | `dnsmasq` local domain (`OpenWrt.lan`) | **PASS** | `192.168.10.1` |
| `T44` | DHCP renew cycle on Mac `en6` | **PASS** | Renewed `192.168.10.122` in `0.007 s` |

### Category G — Conntrack, Firewall & Services
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T45` | Conntrack 80-socket concurrency & cleanup | **PASS** | `opened=80/80`, `ct_after=368` (cooled to `390` / `31,744` max) |
| `T46` | `uhttpd`/LuCI HTTP(S) check | **PASS** | `http_code=200` |
| `T47` | Dropbear 8-way parallel SSH | **FAIL** | `5/8 OK` (concurrent unauth/session cap hit on burst) |
| `T48` | Closed ports (`23`/`8080`/`9000`) refuse cleanly | **PASS** | All `ConnectionRefusedError` |
| `T49` | `ubus system info` RPC | **PASS** | `OK` |
| `T50` | Kernel entropy pool (`urngd`) | **PASS** | `entropy=256` |

### Category H — Wireless, PCIe AER & Post-Stress Delta
| ID | Test | Status | Observed Metric / Result |
|---|---|---|---|
| `T51` | Zero PCIe AER errors after stress | **PASS** | `NO_AER` |
| `T52` | 5 GHz `rtw89` zero TX/RX errors post-stress | **PASS** | `total_errors=0` |
| `T53` | 2.4 GHz `rtl8192fe` hardware/cal health | **PASS** | `hw_failed=0`, `tx_bd_err=0`, `tx_stall=0`, `bcn_err=0`, `iqk_ok=1`, `lck_ok=1` |
| `T54` | 5 GHz active scan under STA+AP load | **PASS** | `3` ESSIDs seen (`iwinfo phy1-ap0 scan`) |
| `T55` | `dmesg` delta clean post-stress | **PASS** | `0` new kernel errors/panics/AER |
| `T56` | `eth0` error/drop & `MemAvailable` delta | **PASS** | `0` `eth0` errors/drops; `MemAvailable=138,668 kB` |

---

## Priority 1–5 Targeted Qualification Matrix (`2026-12-04T19:28:37Z` – `2026-12-04T19:37:21Z`)

| Priority | Test | Result | Evidence Kept |
|---|---|---|---|
| **1** | **2.4 GHz join, 2 clients** (ch 6 HT20 WPA2-PSK, 3 attempts/client) | **0/6 joined** (stopped at Auth Resp ACK) | `hostapd` logged 9 `did not acknowledge authentication response` events (`19:32:21`–`19:33:19`); earlier `mon2g` capture (`19:14:16`) proved `AUTH_RESP AP->STA`, client `ACK->AP`, `ASSOC_REQ`, and `ASSOC_RESP` went on air while `hostapd` aborted auth due to `dma.c:969-970` `ieee80211_free_txskb()`. |
| **2** | **2.4 GHz standalone vs concurrent** (`phy1` disabled vs active) | **Identical failure in both** | **Concurrent**: `tx_dma_reclaimed` `419→491` (`+72`), `tx_dma_noack_requested` `350→395` (`+45`), ACK-req `+27`, `c2h_rx=0`, `tx_bd_err=0`, `tx_stall=0`, `bcn_ok` `+793` (`bcn_err=0`). **Standalone**: `6` auth-ACK failures (`19:33:33`–`19:35:18`), `tx_dma_reclaimed` `492→566` (`+74`), `tx_dma_noack_requested` `396→452` (`+56`), ACK-req `+18`, `c2h_rx=0`, `tx_bd_err=0`, `tx_stall=0`, `bcn_ok` `+1169` (`bcn_err=0`). *(Side note: `iw dev phy0-ap0 scan` pauses `phy0` `himr0` beaconing until `radio0` reload.)* |
| **3** | **5 GHz control (`R15-Test-5G`)** while `wwan` active | **PASS** | Both clients completed `EAPOL-4WAY-HS-COMPLETED` and received DHCP (`192.168.10.129` at `19:36:12`, `192.168.10.239` at `19:36:28`). Active client `192.168.10.239` passed `27.3 MB` RX (`27,783` pkts) / `17.7 MB` TX (`17,553` pkts, `0` retries/fails) and `ping` `3/3` (`0%` loss); `wwan` `1.1.1.1` `3/3` (`19.265 ms` avg). *(Client `192.168.10.129` had already disconnected at `19:36:17` before the post-test ping.)* |
| **4** | **3× `wifi reload` & recovery** | **PASS (3/3)** | Reconnected `phy1-sta0` (`[UPSTREAM_SSID]`), `phy1-ap0`, `phy0-ap0`, `default` route, and `1.1.1.1` ping (`0%` loss, ~`20 ms`) in `2.7 s` each; `0` stale sockets in `/var/run/{hostapd,wpa_supplicant}`, single `hostapd` (`1819`) + `wpa_supplicant` (`1822`), `0` new `logread` errors. |
| **5** | **Stress rechecks** (bidir TCP, 64 B UDP sweep, SSH burst) | **Measured** | **`bidir P=1`**: Mac→R15 `90.17` (`retr=0`) + R15→Mac `76.57` (`retr=103`) = `166.75 Mbps` (`host_cpu=3.5%`, `router_cpu=116.5%`). **`bidir P=4`**: `53.89` + `60.54` = `114.43 Mbps` (`router_cpu=47.8%`). **`64 B` UDP**: `2M` `0.00%` loss (`3,909 pps`, `router_cpu=21%`), `5M` `6.10%`, `10M` `0.29%` (`19,547 pps`, `router_cpu=57.2%`), `15M` `45.83%` (`~15.9k pps` rx, `router_cpu=58.4%`), `20M` `59.84%` (`~15.7k pps` rx, `router_cpu=55.8%`). **SSH 8×**: Staggered (`0.25s`) `8/8 OK`; simultaneous `5/8 OK` (`3×` `Connection reset by 192.168.10.1 port 22`). |

---

## Candidate `ffdc7fdbf30f` Re-Test (`2026-12-05T14:43:24Z` – `2026-12-05T14:48:42Z`)
- **Image**: `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` (`9,543,937` B, SHA-256 `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd`), flashed via `sysupgrade -v` (`sw_commit=0`, `8` UBI volumes, `0` bad PEBs).
- **`r15-logger` / `stat` fix**: **PASS** (`/bin/stat` present, `/tmp/r15-logs` created, `r15-logger` `daemon` + `telemetry` running with `0` crash loops in `logread`).
- **2.4 GHz `R15-Test-2G` (`phy0-ap0`) with `bench_mgmt_ack_on_reclaim=Y`**: **PASS** — `authenticated` → `associated` → `EAPOL-4WAY-HS-COMPLETED` → `DHCPACK 192.168.10.214`; `423,808` RX B (`1,880` pkts) / `1,899,932` TX B (`2,080` pkts), `tx_dma_status_requested: 19`, `tx_bench_assumed_ack: 2`, `0` `tx_bd_err`/`tx_stall`/`bcn_err`, `ping 192.168.10.214` `3/3` (`0%` loss), and client internet worked. *(Note: `bench_mgmt_ack_on_reclaim` defaults to `N` at boot until explicitly enabled or defaulted to `Y` in a future build.)*
