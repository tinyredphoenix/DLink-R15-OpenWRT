# R15 A1 post-baseline bench fixes

Maintainer/build credit: **tinyredphoenix**. The verified v36 branch, tag, and
images remain the unchanged one-unit baseline. This branch is a bench build,
not a new verified release.

| Finding | Candidate change or disposition |
| --- | --- |
| Missing `stat` prevents logger and crashlog from starting | Package the GNU stat utility without weakening the existing private-directory owner/mode check. CI verifies the binary and its target-side alternative. |
| WAN LED blinks despite operational wireless upstream | Detect an associated managed station for `wwan`/`wwan6` and its live default route. White: usable routed uplink or bridged backhaul. Solid amber: carrier or Wi-Fi association but no usable route. Blinking amber: no uplink / topology conflict. This is not an Internet reachability probe. Per-band Wi-Fi lamps indicate an operational local AP, not client count. |
| 2.4 GHz AP stops beaconing after an active scan | Queue a beacon refresh after unpausing at scan completion. Existing hardware-owned descriptor protection still applies. Verify actual beacon recovery on hardware. |
| Air ACK exists but mac80211 reports authentication failure | Count actual TX-status-requested completions separately from no-ACK requests. An opt-in, default-off bench parameter provides a scoped A/B workaround for successful unicast Open System/WPA2 join responses. It does not establish real per-frame TX reports and must not be used to justify a public release. |
| Transient IRQ-affinity and wpad teardown notices | No speculative driver/permission change: affinity settled and three reloads recovered without stale sockets. Retest and escalate only a persistent failure. |
| Bidirectional TCP, small-UDP loss, parallel SSH, PMTU | Track as measured baselines. The corrected TCP parser produced both directions. None of the throughput or service limits has an established driver root cause. |

## Candidate acceptance

1. Install the exact candidate from the already-running OpenWrt using the
   settings-preserving upgrade path, not OEM and not a Bank-1 write.
   Confirm the kept config marker, Bank-0 root, and the new source identity
   using `/rom/etc/r15-build-info`. Do not apply this to the verified baseline.
2. Confirm the packaged `stat` works; verify the logger telemetry/ring
   processes stay up and crashlog initializes the protected directory.
3. Check LEDs with wired WAN, routed Wi-Fi with the WAN cable unplugged,
   associated station before its default route, and no uplink. Check both AP
   lamps independently. Do not conflate LED state with Internet health.
4. Reproduce the WPA2 join with unchanged test settings. Collect
   `tx_dma_status_requested`, `tx_bench_assumed_ack`, DMA, and C2H counters.
   The workaround must start disabled. For a separately controlled A/B on
   the bench, set `/sys/module/rtl8192fe/parameters/bench_mgmt_ack_on_reclaim`
   to `1` temporarily, repeat two clients × three joins (WPA, DHCP, traffic),
   and return it to `0`. An elevated synthetic counter is not air-ACK
   evidence. Keep settings unchanged between arms. Also retain the 5 GHz
   AP+uplink control and monitor beacons before/after a 2.4 GHz AP scan.
5. Production 2.4 GHz status still requires a verified frame-correlated
   hardware/firmware result or a separately designed compatibility policy.
   Do not treat a zero C2H count as proving v7.3 cannot produce reports.

## Hosted update-only builds

Pushes to `fix/r15-bench` build only the SquashFS sysupgrade artifact. The
two-image workflow is retained on `afterhandoff` to requalify first installs.
The bench workflow restores pinned source downloads and a separate OpenWrt
ccache. It prints compiler hit/miss counts; a cold build seeds the cache for
later bench builds. Each run still uses a fresh source tree, target output
and rootfs, and publishes its checksum and exact size. Neither cache
contains an assembled image or site data.
