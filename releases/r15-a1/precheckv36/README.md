# D-Link R15 A1 — verified working baseline

**OpenWrt 6.18.64, `dlink,r15-a1`, `realtek/rtl960x`.**
This is the first generic build observed to boot permanently from Bank 0 on
one D-Link R15 A1. It is a hardware-tested baseline, not an upstream-supported
release or a supported end-user first-install package.

## Exact binaries

These are the unmodified, public, unit-independent `precheckv36` binaries
built from `b28a1283cb20a9184fe4e5c07c61f38b5e5133bd` by
[GitHub Actions](https://github.com/tinyredphoenix/OWRTNative-R15/actions/runs/47382661300).
The commit storing this evidence is not the build source. See
[SHA256SUMS](SHA256SUMS), [byte counts](IMAGE-SIZES.txt), and the two profiles'
build provenance. The initramfs is 5,329,138 bytes, 962,318 bytes below the
6 MiB limit; the SquashFS sysupgrade is 9,543,937 bytes. Neither is an OEM or
D-Link recovery upload.

## What the bench verified

On 2026-12-04 UTC, one unit was observed booting the writable RAM image from
Bank 1, then the generic SquashFS from Bank 0. The first install used
`sysupgrade -n` from the RAM environment. Wired DHCP, a writable UBIFS overlay,
a cold boot, OpenWrt preinit failsafe, a software factory reset and a
physical Reset-button wipe were reported successful. A test config marker
was absent after reset; OpenWrt remained installed and both calibration files
were regenerated from the unit's own factory volume. Sanitized logs confirm
both radios registered and 5 GHz calibration was applied. That evidence
does not establish 2.4 GHz calibration at interface start or traffic on
either band. Offline CI verified the exact images and the extractor's
byte-for-byte parity with the Python generators on 32 synthetic samples.

## Known gaps

- `stat` is missing in this image. The R15 logger crash-loops and crashlog
  initialization fails. The Ethernet IRQ-affinity request also logged a
  non-fatal notice. This snapshot deliberately preserves the tested bytes.
- The bench first-install process replaced the Bank-1 kernel; bootable OEM
  fallback and a supported public first-install path are not verified.
  RAM boot from Bank 0 has not been verified.
- Normal settings-preserving OpenWrt-to-OpenWrt sysupgrade to a distinct image
  remains to be tested, together with dual-band association and traffic,
  2.4 GHz calibration application, and OEM MAC-offset parity.
- No unit calibration files, raw factory dumps, credentials, or device logs
  are included. The hardware report remains with the operator.

See the [build and qualification guide](../../../docs/GENERIC-RELEASE.md).

The [exact source archives](source/README.md) are stored alongside these binaries.
