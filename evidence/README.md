# Evidence, Verification Logs & GPL Documentation

This directory stores the sanitized hardware test reports, kernel/system logs, build provenance, and GPL compliance & vendor hardware-audit references so both human contributors and AI coding agents can verify every claim against primary artifacts.

> [!NOTE]
> All unit MAC addresses, serial numbers, passwords, private Wi-Fi SSIDs, calibration hex contents, and local operator paths have been omitted from every file in `evidence/`.

## 1. Hardware Verification & Logs

| Document | Scope |
| --- | --- |
| [STOCK-OEM-1.06.10-BASELINE.md](verification/STOCK-OEM-1.06.10-BASELINE.md) | Live OEM `1.06.10` (`Linux 4.4.140`) Bank-0 partition table (`/proc/mtd`), UBI geometry (`ubinfo -a`), switch carrier, and boot selectors (`sw_commit=0`, `sw_active=0`, `sw_tryactive=2`). |
| [OEM-TO-OPENWRT-VERIFICATION.md](verification/OEM-TO-OPENWRT-VERIFICATION.md) | Full two-step migration verification (`OEM 1.06.10` → `b28a1283` `initramfs` in `ubi_k1` → permanent Bank-0 SquashFS), cold boot, WPS failsafe, `firstboot` + physical Reset persistence, automatic `ubi_Config` calibration regeneration, and 5 GHz + 2.4 GHz driver diagnostics. |
| [56-TEST-STRESS-REPORT.md](verification/56-TEST-STRESS-REPORT.md) | 56-test stress ledger (`T01`–`T56`), Priorities 1–5 qualification matrix, and candidate `ffdc7fdbf30f` re-test (`r15-logger`/`stat` pass + 2.4 GHz AP join/DHCP/internet pass with `bench_mgmt_ack_on_reclaim=1`). |
| [KERNEL-AND-LOG-AUDIT.md](verification/KERNEL-AND-LOG-AUDIT.md) | Kernel (`dmesg`) and userspace (`logread`) anomaly audit before and after flashing `ffdc7fdbf30f`. |
| [CANDIDATE-ffdc7fdbf30f-PROVENANCE.md](verification/CANDIDATE-ffdc7fdbf30f-PROVENANCE.md) | Reproducible build provenance, exact Git revisions, compiler hashes, calibration parity checks, and verified binary SHA-256 for `ffdc7fdbf30f`. |

### Raw Sanitized Captures (`evidence/logs/`)
- [oem-1.06.10-telnet-raw-sanitized.txt](logs/oem-1.06.10-telnet-raw-sanitized.txt)
- [openwrt-postflash-dmesg.txt](logs/openwrt-postflash-dmesg.txt)
- [openwrt-postflash-logread.txt](logs/openwrt-postflash-logread.txt)
- [post-stress-dmesg.txt](logs/post-stress-dmesg.txt)
- [post-stress-logread.txt](logs/post-stress-logread.txt)

## 2. GPL Compliance & Reference Audit (`evidence/gpl/`)

- [gpl/README.md](gpl/README.md) — GPLv2 compliance guide, corresponding-source archives, SPDX driver inventory, and links to D-Link's official GPL portals.
- Structural & hardware audit reference listings (no copied vendor C/DTS source files):
  - [gpl-top-dirs.txt](gpl/gpl-top-dirs.txt)
  - [gpl-kernel-config-highlights.txt](gpl/gpl-kernel-config-highlights.txt)
  - [gpl-8198d-nand-wdt-tc.txt](gpl/gpl-8198d-nand-wdt-tc.txt)
  - [gpl-nand-wdt-toolchain.txt](gpl/gpl-nand-wdt-toolchain.txt)
  - [gpl-wifi-and-toolchain.txt](gpl/gpl-wifi-and-toolchain.txt)
  - [gpl-8852-toolchain-listing.txt](gpl/gpl-8852-toolchain-listing.txt)
  - [bsp_rtl9607c-files.txt](gpl/bsp_rtl9607c-files.txt)
