# Candidate `ffdc7fdbf30f` Build Provenance & Re-Test Summary

- **Git Commit:** `ffdc7fdbf30f483e4f95490203d4eaf625fa507c`
- **GitHub Actions Run:** `47513335701` (attempt `1`)
- **Pinned Upstream Revisions:**
  - `openwrt`: `5fb8f35f600bd62eae98e20783343972ecfd96ed`
  - `packages`: `b8aaef49a306783d6c5b96e7fdb19338ad53695a`
  - `luci`: `48f93bd9beb6060f9950b261e494f16f572e1a2b`
- **Build Flags:** `allow_dirty=0`, `allow_uncalibrated=1`, `public_mode=squashfs`, `ccache=1`

## Verified Artifacts in `releases/r15-a1/ffdc7fdbf30f/`

| Artifact | Size / Digest |
| --- | --- |
| [`openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin`](../../releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin) | `9,543,937` B · SHA-256 `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd` |
| [`CANDIDATE.json`](../../releases/r15-a1/ffdc7fdbf30f/CANDIDATE.json) | Candidate build metadata |
| [`calibration-parity.txt`](../../releases/r15-a1/ffdc7fdbf30f/calibration-parity.txt) | `PASS: 32 synthetic XML fixtures; all 124 and 1536 bytes match the Python references` + `11` malformed XML negative tests passed |
| [`openwrt-realtek-rtl960x-dlink_r15-a1.manifest`](../../releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1.manifest) | Exact installed package manifest |
| [`openwrt-realtek-rtl960x-dlink_r15-a1.provenance.txt`](../../releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1.provenance.txt) | Exact host compiler + OpenWrt/kernel/backports configuration hashes |

## Hardware Re-Test Outcome (`2026-12-05T14:43:24Z` – `2026-12-05T14:48:42Z`)

- Flashed onto Bank 0 via `sysupgrade -v` (`sw_commit=0`, `8` UBI volumes, `0` bad PEBs).
- **`r15-logger` / `stat` fix (`PASS`)**: `/bin/stat` present, `/tmp/r15-logs` created cleanly, `r15-logger` `daemon` + `telemetry` running with `0` crash loops and `0` errors in `dmesg`/`logread`.
- **2.4 GHz AP (`rtl8192fe`) (`PASS` with `bench_mgmt_ack_on_reclaim=1`)**: Client completed `authenticated` → `associated` → `EAPOL-4WAY-HS-COMPLETED` → DHCPACK + ping `3/3` (`0%` loss) + internet traffic (`423,808` RX B / `1,899,932` TX B, `tx_dma_status_requested: 19`, `tx_bench_assumed_ack: 2`, `0` `tx_bd_err`/`tx_stall`/`bcn_err`).
- **Persistence note**: `bench_mgmt_ack_on_reclaim` defaults to `N` at boot unless `/etc/modules.d/99-rtl8192fe-ack` sets `options rtl8192fe bench_mgmt_ack_on_reclaim=1` (documented in [INSTALL-GUIDE.md](../../INSTALL-GUIDE.md)).
