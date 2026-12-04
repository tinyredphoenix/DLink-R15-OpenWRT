# Recovery Guide

**Verify a recovery option before altering Bank 0.** Preserving the OEM
volumes is necessary, not proof of an automatic fallback or a bootable OEM
image. Keep a local serial path and verified, private backups.

## 1. What the historical watchdog test established

The historical trial had a known-good OEM Bank 1 committed
(`sw_commit=1`). The bootloader consumed the Bank-0 trial request and
persisted `sw_tryactive=2` before attempting to boot Bank 0. A controlled
watchdog/panic reset in that state returned to OEM Bank 1. That result does
not qualify the current image, an uncommitted selector write, a failure before
environment persistence, or the Bank-0 in-place write path.

## 2. What to do when an approved trial fails

Use the serial console to inspect the boot stage and selector state before
assuming a further reset selects another bank. A unit with `sw_commit=0`
normally returns to Bank 0, even with OEM volumes still present. Do not
change the committed selector or make recovery writes based on this guide.

## 3. U-Boot and preinit are different recovery paths

U-Boot rescue depends on the bootloader, storage and network being usable;
offline decoding of rescue variables does not qualify TFTP, HTTP or UART
recovery on the present unit. Linux preinit failsafe requires Linux to boot
far enough to run preinit. Its SSH login depends on an available key and
tested login path, and it is not a supported input path for the Bank-0 updater.

## 4. `6.18` Preinit Failsafe ("Safe Mode"), LED Map & `pstore`/`ramoops` Crashlogs

1. **Front-Panel LED States (`diag.sh` + `08_r15_preinit_failsafe`):**
   - **Amber solid:** early kernel / preinit hardware setup.
   - **Amber medium blink (`100 ms / 100 ms` for `10 s`):** Failsafe button window open (`br-preinit` up on `lan1`..`lan3` as `192.168.1.1`, broadcasting `"Please press button now to enter failsafe"` on UDP port `4919`). Press **WPS** (recommended) or **Reset** to enter Failsafe.
   - **Amber rapid blink (`50 ms / 50 ms`):** Failsafe active (`192.168.1.1`, SSH only on a build with an authorized key available to failsafe and a separately tested login path; the handed-off candidate did not ship a baked key).
   - **Amber slow blink (`200 ms / 200 ms`):** `sysupgrade` flash write in progress (`White` off).
   - **White blink (`200 ms / 200 ms`):** `preinit_regular` — failsafe window closed, booting OpenWrt (`Amber` off).
   - **White solid (`Amber` off):** System booted (`done`).
2. **Extracting Logs in Failsafe & After Panics (`ramoops@e000000`, `1 MiB`):**
   - In failsafe, read `/tmp/failsafe-recovery-info.txt` for the collected
     dmesg and pstore paths and the bridge status. A partial bridge is not
     evidence that every LAN port works. Normal boot restores the prior
     interface selections and only brings back down links raised by preinit.
   - Recovery diagnostics check the mount table before copying pstore.
     The optional `ubi0:rootfs_data` view is only accepted when the boot
     path already attached the matching MTD and the mount is confirmed
     UBIFS and read-only. No UBI attachment or flash write is attempted.
     Missing or conflicting mounts are reported as unavailable.
   - On normal `6.18` reboots (`panic=3` in the R15 DTB), `/etc/init.d/r15-crashlog` archives verified pstore crash records and boot dmesg to the retained UBIFS overlay when writable (up to 8 crash archives). It never unlinks pstore records; matching crash content is deduplicated. If logd is not ready, the archive explicitly records that logread was unavailable.
   - `/etc/init.d/r15-crashlog save` requests a manual archive. `/etc/init.d/r15-logger critdump` requires boot dmesg, RAM-ring records, memory data and interrupts. Check the command status before relying on an archive; collection, synchronization and retention errors do not report success. The RAM ring holds up to three 256 KiB files; critical archives have a separate 12-entry retention limit. The port no longer changes `system.@system[0].log_size` or `log_buffer_size`: logd uses the latter if nonzero, otherwise the former, then the stock default. This upstream ring is separate from the R15 RAM ring.
