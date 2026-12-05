# Install and update guide — D-Link R15 A1

> [!WARNING]
> Experimental firmware, provided as-is and used at your own risk. You are
> responsible for backups, recovery, and any loss of service or device
> damage. Use a spare unit and wired Ethernet for testing. This is not an
> officially supported OpenWrt or D-Link installation guide.

## 1. Choose your starting point

| What is running now? | What to do |
| --- | --- |
| D-Link OEM 1.06.10, with an already-authorized OEM maintenance shell and the verified Bank-0 layout | See [the first-install bench procedure](#2-first-install-from-oem-10610-bench-procedure). It replaces the Bank-1 kernel. |
| D-Link OEM without an authorized maintenance shell or with an unverified layout | **Stop.** There is no qualified general-retail entry point, OEM UI upload, or stock-recovery upload for the OpenWrt files. |
| This native OpenWrt R15 A1 port on Bank 0 | Use only the board-specific `squashfs-sysupgrade.bin` once a compatible successor build has been qualified for your starting release. See the steps below. |
| Different R15 hardware revision, another router, or an unknown build | Do not use these images. Verify the physical label and the running board identifier. |

Neither the raw `initramfs-kernel.bin` nor `squashfs-sysupgrade.bin` is a
D-Link OEM or recovery upload. Do not rename them to try to make them
accepted. The initramfs image is **not needed for updates** once this port is
installed. The project does not provide a guaranteed OEM restore procedure;
use [D-Link support](https://support.dlink.com/ProductInfo.aspx?m=R15) for
official firmware and model-specific service information.

## 2. First install from OEM 1.06.10 (bench procedure)

This is the sequence used successfully on **one R15 A1**, starting with
OEM 1.06.10 booted from Bank 0. It assumes you already have an authorized OEM
maintenance shell. A supported way to obtain that shell on an ordinary retail
unit has not been verified. Do not use instructions for a different boot bank
or use an OEM or recovery upload page as a substitute for shell access.

**This installs in two writes.** The first replaces the Bank-1 OEM kernel
with a temporary OpenWrt RAM kernel. The second replaces the Bank-0 kernel
and root filesystem and creates a new writable overlay. The original Bank-1
kernel is no longer a fallback after the first write. OpenWrt factory reset
does not restore OEM firmware.

### A. Confirm the starting state and prepare the files

Connect your PC to the R15 by **wired LAN** and disconnect WAN. Confirm the
physical label says **R15 A1** and the running OEM version is **1.06.10**.
Use the working OEM maintenance connection to record the current root,
selectors, flash geometry and UBI names:

```sh
cat /proc/cmdline
fw_printenv sw_commit sw_active sw_tryactive
cat /proc/mtd
ubinfo -a
cat /sys/class/ubi/ubi0_3/name
```

The tested starting state was `root=31:9` (OEM Bank 0), `sw_commit=0`,
`sw_active=0` and `sw_tryactive=2`. `ubi0_3` must be the **inactive
`ubi_k1` kernel volume**, not `ubi_r1` or a factory-data volume. Stop
if any identity, selector, volume name, or mount state differs. Do **not**
apply this to a unit booted from Bank 1. Before any write, save verified
off-device backups of your own factory partitions, boot environment and
both banks, and establish a recovery plan. Do not upload those backups.

Download the verified two-stage release images (`initramfs` bridge from
`b28a1283cb20a9184fe4e5c07c61f38b5e5133bd` and Bank-0 `sysupgrade` from
`ffdc7fdbf30f483e4f95490203d4eaf625fa507c`) and compare the PC hashes against
the following:

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin` | 5,329,138 | `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36` |
| `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` | 9,543,937 | `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd` |

```sh
shasum -a 256 openwrt-realtek-rtl960x-dlink_r15-a1-*.bin
```

### B. Boot the temporary OpenWrt kernel from Bank 1

Transfer the **initramfs**, not the SquashFS archive, into the OEM shell's
`/tmp/initramfs.bin` over the isolated wired link. For example, serve only
the verified image on a temporary HTTP server bound to the PC's wired IP and
retrieve it with `wget` from the authorized shell. For example, if the
PC's directly connected wired IP is `192.168.0.2`:

```sh
# On the PC, in a directory containing only the verified bridge image:
python3 -m http.server 8000 --bind 192.168.0.2

# In the already-authorized OEM maintenance shell:
wget -O /tmp/initramfs.bin http://192.168.0.2:8000/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin
```

Close the PC server after the transfer. Check the OEM-side file before writing. The exact file is **5,329,138
bytes**, strictly below **6,291,456 bytes**. The MD5 expected for this
already SHA-256-verified bridge is `46f93d0e734805c710be96c02fb6fe18`.
MD5 here matches the OEM-side tool and is a transfer/readback check, not a
substitute for checking the published SHA-256 on your PC.

```sh
wc -c /tmp/initramfs.bin
md5sum /tmp/initramfs.bin
cat /sys/class/ubi/ubi0_3/name
```

Only after all checks in A and B pass, replace **only `ubi_k1`** and read
back the same number of bytes:

```sh
ubiupdatevol /dev/ubi0_3 /tmp/initramfs.bin
head -c 5329138 /dev/ubi0_3 | md5sum
```

If the write fails or the readback digest differs, **stop; do not
reboot or change selectors**. Only after the digest matches, select the
one-shot Bank-1 boot while leaving `sw_commit=0` unchanged:

```sh
fw_setenv sw_tryactive 1
fw_printenv sw_commit sw_tryactive
```

Confirm `sw_commit=0` and `sw_tryactive=1`, then reboot normally. Do not
manually write `sw_active` or follow this sequence with a Bank-1 commit.

### C. From OpenWrt initramfs, install the Bank-0 image

Use wired Ethernet. If the temporary image does not provide DHCP, the
bench image uses OpenWrt's default LAN address; set the PC on the same
subnet (for example, `192.168.1.2/24` for `192.168.1.1`). Stop if you
cannot establish a trusted maintenance session. Do not try the next step
from an OEM shell or from a persistent root.

```sh
cat /tmp/sysinfo/board_name
uname -r
awk '$2 == "/" { print $1, $3 }' /proc/mounts
cat /sys/class/mtd/mtd5/name /sys/class/mtd/mtd5/flags
fw_printenv sw_commit sw_active sw_tryactive
```

Expected: `dlink,r15-a1`, Linux `6.18.64`, a RAM root (not the persistent
Bank-0 SquashFS), `mtd5` named `ubi_device` with writable flag `0x400`,
and Bank 1 active with `sw_commit=0`. A read-only MTD or mismatched state
is a stop condition. Do not overwrite the bootloader, factory partitions
or `ubi_Config`.

Transfer the **SquashFS sysupgrade** image to the RAM session's `/tmp`.
For example, from the PC after confirming trusted wired SSH access to the
temporary OpenWrt instance:

```sh
ssh root@192.168.1.1 'cat > /tmp/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin' \
  < openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
```

In the RAM session, check its SHA-256 against the table and make sure the
validation succeeds:

```sh
sha256sum /tmp/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
sysupgrade -T /tmp/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
```

Only when both checks pass, run the clean first install. This erases the
OpenWrt settings overlay; do not use `-F` to force it.

```sh
sysupgrade -n /tmp/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
```

### D. Verify the persistent boot

After it reboots, switch the PC back to DHCP and reconnect over wired LAN.
Check `ubus call system board`, `cat /proc/cmdline`, and the mount table.
Expected: `dlink,r15-a1`, `root=/dev/ubiblock0_2`, Bank 0 active and
committed, SquashFS mounted as `/rom`, and a writable `rootfs_data`
overlay. Confirm that calibration regenerated from `ubi_Config` and that
wired management works.

For **2.4 GHz AP (`rtl8192fe`)** on build `ffdc7fdbf30f`, enable the
`bench_mgmt_ack_on_reclaim` parameter persistently so management TX frames
report ACKs to `mac80211`/`hostapd`:

```sh
echo "options rtl8192fe bench_mgmt_ack_on_reclaim=1" > /etc/modules.d/99-rtl8192fe-ack
echo 1 > /sys/module/rtl8192fe/parameters/bench_mgmt_ack_on_reclaim
```

*(Note: `/etc/modules.d/99-rtl8192fe-ack` lives on the writable overlay, so
re-apply it after any `firstboot` or factory reset.)*

**Agent checklist:** Use A → B → C → D without skipping an approval
boundary. Report exact hashes, readback, root and selector observations;
stop at a mismatch or an unavailable authorized shell. Do not include
credentials, private device identifiers or factory data in a report.

## 3. OpenWrt-to-OpenWrt update

If you are updating from an earlier native Bank-0 build (such as `precheckv36`)
to the verified `ffdc7fdbf30f` SquashFS sysupgrade, use the procedure below.
After updating, make sure `/etc/modules.d/99-rtl8192fe-ack` is present if you
use 2.4 GHz AP mode.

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

## 4. What reset means

A running-system factory reset **erases your OpenWrt settings**. On the
tested baseline, both a software reset and a physical Reset while running
returned to Bank-0 OpenWrt, and the factory radio calibration files
regenerated. This is not an OEM restore and does not prove the bootloader
can recover a failed image.

Read the [verified baseline](../releases/r15-a1/precheckv36/README.md),
[release status](STATUS.md), and [first-install qualification gates](FIRST-INSTALL.md)
before planning a test. When sharing evidence, include the exact image
digest, device revision, starting build, UTC timestamps, and sanitized logs.
