# D-Link R15 A1 Bank-0 sysupgrade

The R15 upgrader is maintained as [ordinary shell source](../openwrt-overlay/target/linux/realtek/rtl960x/base-files/lib/upgrade/r15.sh). The existing OpenWrt board patch contains only the integration for this upgrader: validation and execution dispatch, failure handling in stage2, and ramfs dependencies. The builder copies the script into the realtek/rtl960x base files and hashes it as a build input. The release verifier requires both the hooks and their installed implementation. No second upgrade patch layer is applied.

## Checks before an erase

- The native R15 archive is an uncompressed sysupgrade tar with fwtool metadata, the exact R15 member set and CONTROL, and uImage/SquashFS payloads. The normal OpenWrt validator still checks the image's device and signature policy. The R15 checks now run on `sysupgrade -T` and repeat in stage2. `-T` is read-only and does not check the eventual RAMFS, boot environment, or live flash write outcome.
- Stage2 records the source lengths and SHA-256s, validates the requested tar.gz backup from procd's `UPGRADE_BACKUP`, and checks the attached UBI device, slot names and IDs, OEM volume status indicators, capacity, and selector values. The RAMFS explicitly includes the needed readback and backup applets. A missing or inconsistent requested archive is not treated as a no-config upgrade.
- UBI attach is attach-only. Only Bank-0 volume names are removed; all detach/unmount checks finish before removal. Upgrading from preinit failsafe is not supported by the new implementation.

## Writes and result

The updater retains dynamic UBI volumes and the existing IDs. Dynamic `data_bytes` is only a capacity lower bound: each payload must match a SHA-256 readback of its exact length with no update marker set. If configuration preservation was requested, copy the archive into the verified Bank-0 data volume, sync, check the copied digest, and unmount before changing the selector. Keep the source backup in RAM even on failure. Only then set and verify `sw_tryactive=0`, and verify that `sw_commit` was unchanged. Successful completion delegates reboot to OpenWrt. A failed R15 callback invokes the existing NAND failure action and exits stage2 instead of falling through to its “Upgrade completed” message. The preceding R15 error identifies the failing step.

## Release gates

This remains an in-place update, **not atomic or power-cut safe**. If Bank 0 is committed, preserving OEM volumes does not supply automatic fallback. A completed write, selector readback, or reboot is not proof of a successful boot. Do not rely on an unverified UART-less recovery path. Neither the previous upgrade into the candidate nor the regression stubs qualify a forward upgrade from that candidate. In particular, the shipped old upgrader still has the post-write problem: do not use it to install this fix without an independently approved recovery-backed install method.

Run the offline regression checks with `bash tests/r15-bank0.sh`. They use only files and command stubs. Before releasing, build in a separate pinned environment, inspect the new RAMFS and target BusyBox behavior, and qualify preserved and clean-config boots and failure recovery using an approved exact-image hardware plan.
