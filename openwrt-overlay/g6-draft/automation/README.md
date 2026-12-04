# G4/G6/G7/G8 Automation & Qualification Suite

All templates are sanitized and all runtime R15 results for the consolidated release tree remain **UNVERIFIED** until measured on the exact flashed image.

## Consolidated Release Build & Offline Verification (`../`)

- [`../build-release.sh`](../build-release.sh) prepares a clean pinned OpenWrt `6.18.64` tree (`5fb8f35f600bd62eae98e20783343972ecfd96ed`), resets any stale overlay/config/`files/` drift, stages `openwrt-overlay` (`openwrt-target.patch`, `0001`, `0002`, `0003`, `900`, `901`, `rtl8192fe`, `r15-efuse-nvmem`), generates unit calibration into `files/lib/firmware/` from `config_hs.xml`, builds from a clean `r15-g6-packages.config` + `make defconfig` (`umask 022`), and records SHA-256 checksums.
- [`../verify-release-image.sh`](../verify-release-image.sh) unpacks the resulting `sysupgrade.bin`, checks `CONTROL`, `kernel` size/LZMA/`6.18.64`/`dlink,r15-a1` DTB/`bootargs`, `unsquashfs4` rootfs contents, permissions (`go-w`), `.ko` modules, `rtl8192fufw.bin`, and optional/mandatory calibration blobs (`r15-8852ae-efuse.bin`, `r15-8192fe-cal.bin`).

## On-Device Data-Path Qualification

Copy the reviewed `r15-datapath-qualify.sh` and
[`r15-qualify-common.sh`](r15-qualify-common.sh) together. Deploy the exact
reviewed harness revision separately from the approved image. This runner
does not flash, provision calibration, or check forwarding.

- `--check` is read-only apart from evidence files. It requires the R15 A1
  board identity and a unique literal hardware path for each radio. It
  verifies both PCI/PHY bindings and endpoint AER files, the firmware files'
  presence, and live RTL8192FE `cal_loaded`. It does not prove live 5 GHz
  calibration consumption or conducted transmit power.
- `--radio24-cycle` disrupts 2.4 GHz. Use local wired management or serial
  and an AP-only 2.4 GHz configuration; qualify a WDS client separately.
  It uses the role transaction lock, refuses pending UCI, and never
  commits the test channel/mode. The channel lane calls netifd's global
  reload to apply those transient settings. Do not concurrently edit UCI
  through LuCI, scripts, or another shell. The warm-reload lane uses targeted
  radio calls and rechecks the PCI binding after each reload.
- Default channels are 1, 6 and 11 at HT20. `--ht40` explicitly adds the
  channel-6 HT40+/HT40- cases. The runner does not change country or bypass
  coexistence. If the policy or RF environment blocks HT40, record the
  result as such; do not count it as a pass.
- `--bench` measures router-endpoint traffic only. Stage
  [`g6-benchmark.sh`](g6-benchmark.sh) alongside the qualification runner
  and configure at least one explicit endpoint lane; none selected is an
  error. Run [`g8-soak-sampler.sh`](g8-soak-sampler.sh) separately.

`OUT_DIR` must not already exist; the runner creates it with mode 0700.
Keep raw dmesg/benchmark logs private and sanitize them before sharing.
Failed restoration is reported separately; retain `restore.log` and check
runtime state from local management. This cleanup does not survive
SIGKILL, power loss or a hung kernel. A missing AER file or a reset/wrapped
dmesg ring invalidates the affected lane rather than proving zero errors.

## G4 Roaming

- [`usteer-roaming.uci`](usteer-roaming.uci) configures one FT-SAE SSID on `radio0` (`rtw89_8852ae`) and `radio1` (`rtl8192fe`), with 802.11k neighbor/beacon reports, 802.11v BSS transition, and a matching mobility domain.
- [`apply-usteer-roaming.sh`](apply-usteer-roaming.sh) prints by default; `--apply` requires replacing all `REPLACE_WITH_*` peer values and shared passphrase. It backs up UCI config before committing.
- [`AX6000-FT-PEER.md`](AX6000-FT-PEER.md) documents reciprocal `r0kh`/`r1kh`, NAS ID, mobility-domain, and verification alignment.

## G7 Role Bundles

Each role has a standalone UCI bundle in `profiles/`, an `apply-ROLE.sh` wrapper (dry-run by default), and a `verify-ROLE.sh` wrapper (read-only UCI/ubus checks):

- `router-dhcp-ipv6`
- `router-static-ipv6`
- `router-pppoe-ipv6`
- `router-vlan-pppoe-ipv6`
- `bridged-ap`
- `wired-repeater`
- `wireless-repeater-wds`

For role changes, run the wrapper without arguments to review a redacted
template. With `--apply`, the helper stages copies of the four OpenWrt
configuration files and schedules the change only after an independent
rollback watchdog has acknowledged its deadline. The default is 180 seconds;
`--rollback-timeout` accepts 60–900 seconds. Zero does not disable rollback.

Save the transaction ID shown at submission. Open a **new** management
connection on the intended LAN, check forwarding and management reachability
for the intended role, and then confirm:

```sh
sh apply-role-profile.sh --status txn.ABC123
sh apply-role-profile.sh --confirm txn.ABC123
```

Use `--rollback txn.ABC123` for early rollback. A second apply is rejected
while a transaction is active. Do not edit UCI through LuCI or another shell
until the transaction is resolved. The private backup and reload log are
under `/var/run/r15-role`; a reboot or power loss clears this runtime state.
If the status is `rollback-failed`, read the log and retry the explicit
rollback from local management or serial access. These controls do not
provide crash-atomic or power-loss rollback.

## G6 Benchmark & G8 Soak

[`g6-benchmark.sh`](g6-benchmark.sh) has two modes. Run it only during
the approved device batch, with an iperf3 server bound to an explicit IP
on the intended peer. Both modes bind the client source, check the
expected route before and after each session, and require received bytes
for both TCP/UDP and both directions. Use current iperf3 with the JSON
receiver summary, and use numeric addresses (canonical IPv6 for the gateway).

- **Router endpoint (default):** set e.g. `LAN_HOST`, `LAN_SOURCE`,
  `LAN_IFACE`. Use the same tuple for `WAN_*`, `WIFI_*`, or `WG_*`.
  `WG_IFACE` defaults to `wg0`; give `WG_PEER` the intended peer's public
  key. Both of that peer's counters must grow for each session. Endpoint
  results do not prove forwarding. If a Wi-Fi endpoint result uses
  `br-lan`, verify the server's wireless attachment separately.
- **Routed forwarding:** run `g6-benchmark.sh --forwarding` on the traffic
  client, not the router. Set `PEER_HOST`, `PEER_SOURCE`, `PEER_IFACE` and
  `R15_GATEWAY`. Put the server behind the other side of the intended R15
  path, not on R15 itself. Record the topology, role verification and
  physical ingress/egress or association evidence separately. For PPPoE
  and VLAN/FTTH, this still needs the actual PPPoE session, VLAN and peer
  topology evidence; a route lookup alone cannot prove those. For bridged
  AP/WDS, use peer-to-peer iperf with verified bridge membership and
  no alternate uplink: a routed gateway assertion is not a bridge test.
- **SQM:** do not infer latency under load from the throughput samples.
  The former automatic `PING_HOST` lane is removed: it did not prove
  overlap or ingress shaping. For an SQM claim, collect idle RTT and RTT
  overlapping peer forwarding traffic in both directions, with timestamps
  and evidence of traffic on both the actual egress CAKE and ingress IFB
  CAKE qdiscs. Review separately from the raw endpoint results.

`status.txt` is `incomplete` until every selected session succeeds. A
`*-measured` result is not a throughput, offload or latency threshold pass.

### Soak evidence

Run [`g8-soak-sampler.sh`](g8-soak-sampler.sh) separately on the approved
test image with both radios bound, Wi-Fi interfaces up, and debugfs available.
Keep the role, radios and expected data path unchanged for a run. The sampler
does not configure load or provide an RF, offload, recovery, or throughput pass.

- Use a new `OUT_DIR` under the actual `/tmp` tmpfs or an NFS/SMB mount
  beneath `/mnt`; a flash-backed directory with a matching name is rejected.
  For the long batch, use a durable log server and run the watcher against
  the server's local filesystem. Tmpfs output is lost on reboot.
- The first sample is due after one interval; a shorter final interval
  still has a sample. Each timestamp and boot ID is recorded. Missing
  collectors, changed PCIe endpoint AER counters, late samples, reboot
  evidence, mount changes, and low space invalidate the run. Retention keeps
  the last `MAX_SAMPLES` raw directories plus the whole journal. Preserve
  private raw evidence separately if every raw sample must be reviewed.
- `SOAK_MODE=idle` skips 5 GHz SER polling. This does not prove the radio
  stayed asleep. `SOAK_MODE=loaded` requires `LOAD_IFACE` plus traffic
  started and monitored on a peer. Both RX and TX byte counters must
  increase each interval on that interface; this is a liveness assertion,
  not a measurement of applied load or forwarding. Missing SER is explicit;
  use `SOAK_REQUIRE_SER=1` if that diagnostic is mandatory for the lane.
- Defaults: `DURATION_SECONDS=259200`, `INTERVAL_SECONDS=60`,
  `MAX_LAG_SECONDS=15` (must not exceed the interval). Retention
  defaults to 12 raw samples on tmpfs and 120 on a network mount.
  A failure can leave a hidden partial sample for diagnosis. Never append
  another run to that directory.

Run [`r15-soak-verify.py`](r15-soak-verify.py) from the peer before the
sampler starts, against the new run's `manifest.txt`. For example, from the
directory containing the verifier:

```sh
python3 r15-soak-verify.py --follow --wait-start 120 /srv/r15/run-001/manifest.txt
```

Without `--follow`, it verifies a copy after the run. Only a complete
schedule with a terminal record counts as continuity evidence. An endpoint
AER match does not rule out root-port errors or other kernel faults. Review
the counters, logs, and independent traffic results before making a device
qualification decision. Do not publish private station, kernel or peer logs.

### IRQ affinity evidence

The target service retries on boot, net add/move and logical interface-up.
It uses the online CPU list and the exact IRQ action names. On a shared
line, the first confirmed request wins, in Ethernet, 5 GHz, then 2.4 GHz
order; a failed request does not claim the line. Record the read-only
service status during the approved device batch:

```sh
/etc/init.d/r15-irq-affinity status
```

Status 0 means requested and effective CPU placement was confirmed. Status
3 means incomplete (an IRQ is missing, a CPU is offline, or effective
affinity is unavailable). Status 1 means failure, ambiguous discovery, or
a readback mismatch. A requested mask by itself is not proof of effective
placement or throughput.


### Timed FT/usteer apply

Dry-run the template without showing secrets. For an actual change, keep a
separate root-owned mode-0600 UCI file with verified BSSIDs, matching SSID,
passphrase and mobility domain, and reciprocal 256-bit r0kh/r1kh keys.
Leave the existing usteer service enabled and running, and disable or migrate
other active LAN APs explicitly (the helper will not delete them). Use
`apply-usteer-roaming.sh --apply --profile-file /root/r15-ft-private.uci`.
The transaction changes only wireless and usteer, then reloads both under the
same rollback timer as the role helper. Confirm only after reconnecting and
checking both BSSs and usteer. The offline checks do not prove reciprocal
configuration on an external AP or successful client roaming.
