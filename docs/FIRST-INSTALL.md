# D-Link R15 A1: first-install qualification

**Release status: no public first-install artifact or procedure is qualified.**
This guide identifies what must be proven; it is not a sequence of flash commands.

A one-unit bench installation of [precheckv36](../releases/r15-a1/precheckv36/README.md)
did reach permanent Bank-0 OpenWrt and survive reset. Its temporary boot
replaced the Bank-1 kernel. That is not a verified stock fallback or a
supported public migration. Read the [public install guide](INSTALL-GUIDE.md)
before attempting any image update.

## Start from stock

For a new-user test, start from a normal R15 A1 stock management UI. Record the
hardware revision, stock firmware version, sales region if marked, wired LAN
status, and actual starting mode. If stock was restored, record which firmware
file was used, its SHA-256, the documented source and recovery procedure, and
the reboot outcome. A recovery page or HTTP success is not proof of stock
boot. Do not assume a restored OEM UI has restored factory bootloader settings.

A bench R15 A1 has been returned to normal stock 1.06.10. This is a useful
software baseline but was obtained through a bench recovery and restore, not
an untouched retail-unit reproduction. The restored UBI layout had the vendor
kernel and root volumes with no OpenWrt rootfs_data. A host fixture exercises
that layout with the native Bank-0 writer; it does not qualify a hardware write.

> **Observed retail variant (`UNVERIFIED` / `NOT RUN`):** India (`IN`) Rev A1
> retail units (`P/N: OR15IINA1E`) can ship with OEM **`1.30.02`**, which is
> newer than the verified **`1.06.10`** `/atsq.txt` migration entry point. Do
> not assume `/atsq.txt` or downgrade behavior on `1.30.02` until tested.

## Choose the right image

| Artifact | Intended use |
| --- | --- |
| Manufacturer stock recovery/update image | Restore or update OEM through the documented, model-specific vendor route. |
| Model-specific OpenWrt first-install artifact or documented installer | Move from stock to a native OpenWrt flash boot. **Not yet qualified for public use on R15 A1.** |
| OpenWrt R15 A1 squashfs-sysupgrade image | Update a supported installed OpenWrt build, or supply a verified image to a separately qualified installer. **Not an OEM upload.** |
| OpenWrt raw initramfs uImage | Boot with a compatible, qualified loader. **Not an OEM recovery container or a persistent install.** |

The [R15 A1 manual](https://support.dlink.com/resource/PRODUCTS/R15/R15_A1_Manual_v1.04%28WW%29.pdf#page=96)
documents the normal OEM Upgrade page for D-Link firmware. It does not
qualify uploading the project sysupgrade or raw initramfs. Never rename them
to imply compatibility or substitute a similarly named model's instructions.

## Acceptance gates

1. Qualify the exact documented first-entry path for stock R15 A1, including
   accepted image format, starting OEM revision/region, verified recovery,
   target bank and protected regions. Keep the rescue path independent.
2. Verify the exact artifact and device layout before any irreversible operation.
   On a RAM installer, confirm the expected writable UBI and environment
   partitions and that no target volume is mounted. A format-only check is not
   a live write or boot test. Keep the exact proof with the image checksum.
3. Verify the device boots the exact native OpenWrt build from Bank 0 and not
   from RAM or the OEM bank. Check wired link, DHCP and management access.
4. Prove another cold boot and a normal OpenWrt factory reset both return to
   the same image. A configuration reset must not install OEM or change banks.
5. Use the installed OpenWrt's normal sysupgrade flow for a second distinguishable
   image. Test clean and preserved configuration, and confirm the new installed
   build and wired/radio behavior. No recovery-page update, temporary updater
   replacement, or manual selector adjustment should be required.
6. Before public release, prove each unit retains its own calibration and MACs
   across installation, reset and update. Do not ship another unit's calibration,
   factory dumps, debug accounts or keys. See [CALIBRATION.md](CALIBRATION.md).

Record attempt date in UTC, exact starting version, operation, artifact SHA-256,
literal output, actual boot/root evidence and disposition separately. Preserve
failures as well as successful runs. For upgrade limits see [BANK0-UPGRADE.md](BANK0-UPGRADE.md)
and for recovery limits see [RECOVERY.md](RECOVERY.md).
