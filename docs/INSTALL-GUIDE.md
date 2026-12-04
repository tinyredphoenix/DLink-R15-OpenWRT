# Install and update guide — D-Link R15 A1

> [!WARNING]
> Experimental firmware, provided as-is and used at your own risk. You are
> responsible for backups, recovery, and any loss of service or device
> damage. Use a spare unit and wired Ethernet for testing. This is not an
> officially supported OpenWrt or D-Link installation guide.

## 1. Choose your starting point

| What is running now? | What to do |
| --- | --- |
| D-Link OEM firmware, including 1.06.10 | **Stop here.** No public first-install path has been qualified. The successful install was a single-unit bench result and replaced the Bank-1 kernel during the RAM hop. It does not prove stock Bank-1 fallback, recovery, or repeatability on a retail device. |
| This native OpenWrt R15 A1 port on Bank 0 | Use only the board-specific `squashfs-sysupgrade.bin` once a compatible successor build has been qualified for your starting release. See the steps below. |
| Different R15 hardware revision, another router, or an unknown build | Do not use these images. Verify the physical label and the running board identifier. |

Neither the raw `initramfs-kernel.bin` nor `squashfs-sysupgrade.bin` is a
D-Link OEM or recovery upload. Do not rename them to try to make them
accepted. The initramfs image is **not needed for updates** once this port is
installed. The project does not provide a guaranteed OEM restore procedure;
use [D-Link support](https://support.dlink.com/ProductInfo.aspx?m=R15) for
official firmware and model-specific service information.

## 2. Prepare an OpenWrt-to-OpenWrt update

**Current gate:** `precheckv36` is a boot/reset baseline, not evidence of a
normal settings-preserving update to a second image. It also has a confirmed
2.4 GHz client-join issue. Use the procedure below only with a successor
explicitly qualified against your installed version. Builds labeled
*bench candidate* are intended for qualification, not for normal users.

1. Connect by Ethernet, identify the exact board and current release, and
   confirm this is the native port running Bank-0 SquashFS. Save a configuration
   backup off-device. Keep factory data, unit MAC addresses, calibration, and
   credentials private. Have a recovery plan before writing anything.
2. Download the compatible R15 A1 SquashFS image and its published SHA-256.
   Check the file on your PC, then verify the digest again after copying it
   into the router's `/tmp`. Do not use the initramfs or an OEM image.

   On the already-installed router, these commands only inspect identity and
   validate the staged file; they do not flash it:

   ```sh
   ubus call system board
   cat /proc/cmdline
   sha256sum /tmp/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
   sysupgrade -T /tmp/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
   ```

   Expected identity: `dlink,r15-a1`, and the installed Bank-0 root should
   identify `ubi_r0` / `/dev/ubiblock0_2`. Stop if the identity, SHA-256, or
   validation does not match. A passing `-T` checks compatibility; it does
   not prove the device will boot after writing.
3. For a qualified release, use LuCI **System → Backup / Flash Firmware**,
   keep settings for a normal update, and confirm only after the validation
   above passes. The equivalent SSH invocation on installed OpenWrt is:

   ```sh
   sysupgrade /tmp/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
   ```

   Do not force compatibility, write raw partitions, change boot selectors,
   or interrupt power. A clean upgrade (`-n`) deliberately discards
   settings and is a separate test, not the routine update path.
4. After reboot, confirm the new build identity, the Bank-0 root, wired
   DHCP and administrative access. Verify that any configuration marker you
   intended to keep survived. Test Wi-Fi association, WPA completion, DHCP,
   and traffic separately for each band.

## 3. What reset means

A running-system factory reset **erases your OpenWrt settings**. On the
tested baseline, both a software reset and a physical Reset while running
returned to Bank-0 OpenWrt, and the factory radio calibration files
regenerated. This is not an OEM restore and does not prove the bootloader
can recover a failed image.

Read the [verified baseline](../releases/r15-a1/precheckv36/README.md),
[release status](STATUS.md), and [first-install qualification gates](FIRST-INSTALL.md)
before planning a test. When sharing evidence, include the exact image
digest, device revision, starting build, UTC timestamps, and sanitized logs.
