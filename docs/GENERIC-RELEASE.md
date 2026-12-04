# Generic D-Link R15 A1 OpenWrt build

**Status: release candidate; not approved as a public first-install procedure.**
This branch builds OpenWrt Linux 6.18.64 for `dlink,r15-a1` /
`realtek/rtl960x`. Neither output is an OEM factory or D-Link recovery
upload. A vendor-supported initial entry point has not been established.

## Reproduce on GitHub Actions

The [candidate workflow](COMMUNITY-RELEASE.md) is scoped to the protected
`community-candidate` branch and builds sysupgrade only. It caches upstream
source downloads and compiler results. The dual-image procedure below is
for first-install qualification; it is not needed for routine updates.
Both profiles use the pinned OpenWrt, packages and LuCI commits, fresh
target workspaces and no private site, SSH, or calibration data.

To reproduce the exact workflow steps on an Ubuntu 24.04 host with the
workflow's listed dependencies, run as a non-root user from a clean commit:

```sh
ram_run=$(mktemp -d)
disk_run=$(mktemp -d)
RUNNER_TEMP="$ram_run" bash .github/scripts/r15-hosted-build.sh prepare
RUNNER_TEMP="$ram_run" bash .github/scripts/r15-hosted-build.sh initramfs
RUNNER_TEMP="$disk_run" bash .github/scripts/r15-hosted-build.sh prepare
RUNNER_TEMP="$disk_run" bash .github/scripts/r15-hosted-build.sh squashfs
```

When both profiles are requested explicitly, successful builds produce
`openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin` and
`openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin`.
Use the artifact's `SHA256SUMS`, `IMAGE-SIZES.txt`, build logs,
resolved buildinfo, source provenance and calibration parity logs. The hosted
build rejects an initramfs at or above 6,291,456 bytes; no particular size or
hash is claimed without the final artifact.

## What each image does

- **Initramfs:** wired-only maintenance profile, with an embedded root and
  bank-independent `rdinit=/init`; no default automatic UBI attachment from
  its DTB. The UBI MTD is writable; boot, Config0, Config1 and ODM remain
  read-only. Writable does not mean installation is authorized or automatic.
- **SquashFS:** uses the Bank-0 DTB root policy. The existing R15 sysupgrade
  handler only replaces the Bank-0 kernel/root and the user overlay. The
  environment helper maps the two 128 KiB U-Boot environment partitions by
  name. The handler selects a Bank-0 trial, **not** an automatic permanent
  commit. Long-term boot still depends on the committed selector and working
  bootloader state. Neither image edits the commitment at first boot.
- **Radio data:** the installed kernel already attaches `ubi0` to boot. On
  every normal boot, after mounting the root overlay and before normal
  kmodloader, the procd preinit hook checks for both calibration files. On
  absence it validates the MTD and UBI identity and mounts
  `ubi0:ubi_Config` read-only, invokes the native Expat helper and unmounts it
  before publishing either file. Paths are on merged `/lib/firmware`, not
  direct edits to overlayfs's backing directory. A uci-defaults hook retries
  if provisioning was unavailable during preinit. Do not add these generated
  files to sysupgrade backup lists. Missing or malformed calibration is not
  substituted with another unit's data. The helper uses no on-router Python.
- **Identity:** firmware uses device-local factory MAC cells. Recheck
  `ODM+0/+1/+2` against OEM on hardware; `ODM+3` remains the 5 GHz source.
  This calibration contract retains the existing 2.4 GHz RFE3/ETSI treatment;
  broader regulatory validation is outstanding.

The offline SquashFS audit unpacks the image with `unsquashfs4`, validates the
installed native extractor and hooks, and rejects private input filenames,
private key signatures, account password hashes and static MAC configuration.
Absence of private inputs is enforced by the clean build path as well as
scanning; generic signatures are not a universal search for arbitrary
unknown secrets. The initramfs gate parses and scans the embedded newc archive
and validates the final DTB and uImage CRCs.

Public CI checks 32 synthetic XML samples against the original Python
generators. The same parity test can validate a local factory sample without
uploading or emitting calibration or identity data:

```sh
python3 tests/r15-generic-calibration.py --private-sample /private/path/to/config_hs.xml
```

## Hardware release gates (not met by CI)

1. Prove an authorized first-install path, with independently tested stock
   recovery. Boot the exact RAM binary from each slot and verify root in RAM,
   wired reachability, and the actual MTD protection flags.
2. Install the exact generic SquashFS to Bank 0. Verify flash readback,
   preservation of Bank 1 and factory volumes, normal wired network and an
   ordinary cold boot. Confirm the committed selector behavior separately.
3. Verify both radios load this unit's generated data; verify parity privately
   and check actual MAC assignments and regulatory behavior.
4. Test settings-preserving sysupgrade, `sysupgrade -n`, and
   `firstboot`/hardware reset. After each, confirm Bank 0 still boots OpenWrt
   and calibration is present and loads correctly when absent before boot.
5. Review the kernel/backports changes, packaging and firmware license for
   upstream submission; do not advertise an upstream-supported image before
   upstream acceptance or an end-user installation path before step 1.
