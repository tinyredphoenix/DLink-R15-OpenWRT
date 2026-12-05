# Verified Release Candidate `ffdc7fdbf30f` (SquashFS Sysupgrade)

- **Source Commit:** `ffdc7fdbf30f483e4f95490203d4eaf625fa507c`
- **GitHub Actions Build Run:** `47513335701` (attempt `1`)
- **OpenWrt / Feeds Provenance:**
  - `openwrt`: `5fb8f35f600bd62eae98e20783343972ecfd96ed` (Linux `6.18.64`, `realtek/rtl960x`)
  - `packages`: `b8aaef49a306783d6c5b96e7fdb19338ad53695a`
  - `luci`: `48f93bd9beb6060f9950b261e494f16f572e1a2b`

## Checksums

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` | 9,543,937 | `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd` |

Pair this image with the `precheckv36` (`b28a1283`) Stage-1 `initramfs` bridge when migrating from stock OEM `1.06.10` (see [INSTALL-GUIDE.md](../../../INSTALL-GUIDE.md)):
- [precheckv36 initramfs bridge](../precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin) (`5,329,138` B, SHA-256 `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36`)

## Key Changes Verified Over `precheckv36`

- Packaged GNU/BusyBox `stat` so `/usr/sbin/r15-logger` and `/etc/init.d/r15-crashlog` run cleanly with `0` crash loops.
- Added `rtl8192fe.bench_mgmt_ack_on_reclaim` parameter (must be persisted via `echo "options rtl8192fe bench_mgmt_ack_on_reclaim=1" > /etc/modules.d/99-rtl8192fe-ack` so 2.4 GHz AP clients pass auth, DHCP, and traffic across reboots).
- Improved 2.4 GHz AP scan-resume beaconing and WAN LED status behavior.

See [evidence/](../../../evidence/README.md) for sanitized verification reports, kernel logs, and GPL source provenance.
