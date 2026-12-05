# D-Link R15 (Rev A1) — OEM to Permanent OpenWrt Guide (Human & AI)

This guide documents the generic, repeatable procedure to move a stock **D-Link R15 (Hardware Revision A1)** from OEM firmware (tested on `1.06.10`) to permanent **OpenWrt `6.18.64`** on Bank 0 — including full OEM backups, a **For Humans** walkthrough, a **For AI Assistants** runbook, and **OEM Recovery Restore**.

> [!CAUTION]
> - **Never** upload OpenWrt `.bin` images into the D-Link OEM Web UI (`Management > Upgrade`) or the U-Boot `/upg` recovery page.
> - **Never** overwrite `mtd0` (`boot`), `mtd3`/`mtd4` (`Config0`/`Config1`), `mtd6` (`ODM`), or `ubi_Config`. `ODM` holds your unit's factory MACs, and `ubi_Config` (`config_hs.xml`) is read at first boot (and after every factory reset) to generate your router's unique Wi-Fi calibration files.

---

## Required OpenWrt Files

From the verified GitHub Release (`initramfs` bridge from `b28a1283cb20a9184fe4e5c07c61f38b5e5133bd` + permanent Bank-0 SquashFS from `ffdc7fdbf30f483e4f95490203d4eaf625fa507c`):

1. **Stage 1 (`initramfs`, strictly `< 6 MiB` / `6,291,456` B):**
   - `openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin` (`5,329,138` B)
   - SHA-256: `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36`
2. **Stage 2 (Permanent Bank-0 SquashFS + Kernel):**
   - `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` (`9,543,937` B)
   - SHA-256: `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd`

Verify both hashes on your PC first:
```sh
shasum -a 256 openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
```

---

## Part 1 — For Humans (Step-by-Step)

### Step 1: Open Diagnostic Telnet (Within 300s of Boot)
1. Disconnect the router's **WAN** cable and connect your PC directly to a **LAN** port via Ethernet.
2. Power-cycle the router and wait ~35 seconds until `http://192.168.0.1/` responds.
3. Within the **first 300 seconds (5 minutes)** of uptime, run:
   ```sh
   curl -i http://192.168.0.1/atsq.txt
   ```
   *(Returns `HTTP/1.1 200 OK` and starts `telnetd` on port 23; after 300s it returns `404` until the next reboot.)*
4. Connect via Telnet (`telnet 192.168.0.1` or a Python TCP client) with username `admin` and your router's admin password.

### Step 2: Back Up Everything from OEM (Mandatory Before Any Write)
Keep all backups **strictly local and offline** (they contain unit MACs, Wi-Fi keys, and calibration).
1. Inspect your active bank, boot selectors, and UBI volumes:
   ```sh
   fw_printenv sw_commit sw_active sw_tryactive
   cat /proc/cmdline
   cat /proc/mtd
   grep -H . /sys/class/ubi/ubi0_*/name
   ```
2. Back up **every** critical partition and volume to your PC (e.g. via `nc <PC_IP> <PORT>`):
   - **Raw MTD partitions**: `mtd0` (`boot`), `mtd1` (`env`), `mtd2` (`env2`), `mtd3` (`Config0`), `mtd4` (`Config1`), `mtd6` (`ODM`), and `mtd7` (`all` full NAND span). *(Note: `mtd0` preloader uses non-standard OOB layout; if OEM `nanddump` fails on `mtd0`/`mtd6`, you can also dump `/dev/mtd0ro`–`/dev/mtd6ro` once booted into OpenWrt `initramfs` in Step 3.)*
   - **UBI volumes**: `ubi_k0` (`ubi0_1`), `ubi_r0` (`ubi0_2`), `ubi_k1` (`ubi0_3`), `ubi_r1` (`ubi0_4`), `ubi_Config` (`ubi0_5`), `ubi_mydlink` (`ubi0_6`), `ubi_app` (`ubi0_7`).
   - **Config XML**: `/var/config/config_hs.xml`.
3. Verify SHA-256 hashes of all saved backup files on your PC before proceeding.

### Step 3: Flash `< 6 MiB` `initramfs` to the Unmounted Kernel Volume
Check which bank OEM is currently booted from:
- If `/proc/cmdline` shows `root=31:9` (`ubi_r0` mounted as `/`), **Bank 0 is mounted**: target **Bank 1 (`ubi_k1`, `/dev/ubi0_3`)** and use `sw_tryactive 1`.
- If OEM is running on **Bank 1**, target **Bank 0 (`ubi_k0`, `/dev/ubi0_1`)** and use `sw_tryactive 0`.

1. Start an HTTP server in the image folder on your PC (`python3 -m http.server 8000`).
2. On the router (OEM Telnet), download `initramfs`, verify size (`< 6,291,456` B) and MD5 (stock OEM BusyBox has `md5sum`, not `sha256sum`), write to the **unmounted** `ubi_k*` volume, and verify readback before setting `sw_tryactive`:
   ```sh
   wget -O /tmp/initramfs.bin http://<PC_IP>:8000/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin
   wc -c /tmp/initramfs.bin
   md5sum /tmp/initramfs.bin

   cat /sys/class/ubi/ubi0_3/name   # confirm ubi_k1 (or ubi0_1 for ubi_k0)
   ubiupdatevol /dev/ubi0_3 /tmp/initramfs.bin
   head -c "$(wc -c < /tmp/initramfs.bin)" /dev/ubi0_3 | md5sum

   # Only if readback MD5 matches: arm one-shot boot (1 for ubi_k1, 0 for ubi_k0)
   fw_setenv sw_tryactive 1
   reboot
   ```

### Step 4: Flash Permanent Bank-0 OpenWrt (`sysupgrade -n`)
1. Wait ~45 seconds for OpenWrt `initramfs` to boot (solid white power LED). Set your PC's wired interface to `192.168.1.2/24` if DHCP isn't running in `initramfs`, then connect:
   ```sh
   ssh root@192.168.1.1
   ```
2. Verify `ubi_device` (`mtd5`) is writable (`0x400`) and check selectors:
   ```sh
   cat /sys/class/mtd/mtd5/flags
   fw_printenv sw_commit sw_active sw_tryactive
   ```
3. Stream `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` to `/tmp/sysupgrade.bin`, verify SHA-256, run `sysupgrade -T`, and flash permanently:
   ```sh
   # From PC:
   ssh root@192.168.1.1 'cat > /tmp/sysupgrade.bin' < openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin

   # On router:
   sha256sum /tmp/sysupgrade.bin
   sysupgrade -T /tmp/sysupgrade.bin
   sysupgrade -n /tmp/sysupgrade.bin
   ```
4. After reboot (~60s), switch your PC back to **DHCP** (`192.168.1.x`), SSH to `root@192.168.1.1`, confirm permanent Bank-0 boot & self-calibration, and enable the persistent 2.4 GHz `rtl8192fe` ACK parameter:
   ```sh
   cat /proc/cmdline          # should show root=/dev/ubiblock0_2
   fw_printenv sw_commit      # if 1, run: fw_setenv sw_commit 0 && fw_setenv sw_tryactive 2
   ls -l /lib/firmware/rtw89/r15-8852ae-efuse.bin /lib/firmware/rtlwifi/r15-8192fe-cal.bin

   # Persist 2.4 GHz AP management-ACK fix across reboots (and apply immediately):
   echo "options rtl8192fe bench_mgmt_ack_on_reclaim=1" > /etc/modules.d/99-rtl8192fe-ack
   echo 1 > /sys/module/rtl8192fe/parameters/bench_mgmt_ack_on_reclaim
   ```
   *(Note: If you run `firstboot` / factory reset later, re-run the `echo "options rtl8192fe ..."` line afterward since `/etc/modules.d/` lives on the writable `/overlay`.)*

---

## Part 2 — For AI Assistants (Copy-Paste Prompt)

If you want an AI coding/terminal assistant to execute the migration safely for you, paste this prompt:

```text
Install permanent Bank-0 OpenWrt on my D-Link R15 A1 connected via direct wired Ethernet (WAN disconnected).

Files:
- Stage 1 initramfs (< 6 MiB): <PATH_TO>/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin
- Stage 2 sysupgrade: <PATH_TO>/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
- OEM admin password: <YOUR_PASSWORD> (do NOT print or save credentials, MACs, or secrets in any output/file)

Rules & Sequence:
1. Verify wired Ethernet interface, active carrier, and route to 192.168.0.1 first (never use Wi-Fi).
2. Verify both image SHA-256 hashes locally before transferring anything.
3. If port 23 is closed, trigger http://192.168.0.1/atsq.txt (only works within 300s of boot; if 404, stop and ask me to power-cycle). Connect read-only over Python TCP port 23 (handling Telnet IAC 255).
4. Record /proc/cmdline, /proc/mtd, ubinfo -a, and fw_printenv sw_commit sw_active sw_tryactive.
5. Back up all OEM partitions/volumes locally (mtd0..mtd7, ubi_k0..ubi_app, /var/config/config_hs.xml) to a private backup folder (chmod 600) and record their SHA-256s. (If OEM nanddump fails on raw mtd0/mtd6, dump them once inside OpenWrt initramfs.)
6. Determine the unmounted kernel UBI volume from /proc/cmdline (ubi_k1 /dev/ubi0_3 if OEM is on Bank 0; ubi_k0 /dev/ubi0_1 if OEM is on Bank 1). Never overwrite boot, Config0, Config1, ODM, or ubi_Config.
7. Transfer initramfs to /tmp/initramfs.bin, verify size (< 6,291,456 B) and MD5, run ubiupdatevol on the unmounted ubi_k* volume, verify flash readback MD5 matches BEFORE setting fw_setenv sw_tryactive, then reboot.
8. Connect to OpenWrt initramfs over wired SSH (192.168.1.1; set temporary manual 192.168.1.2/24 on the wired adapter if needed). Verify mtd5 flags=0x400, transfer sysupgrade.bin, verify SHA-256, run sysupgrade -T, and run sysupgrade -n.
9. After reboot, switch the wired adapter back to DHCP, verify 192.168.1.x lease, confirm root=/dev/ubiblock0_2, ensure sw_commit=0 and sw_tryactive=2, verify r15-calibration generated both radio calibration files from ubi_Config, and persist the 2.4 GHz AP fix:
   echo "options rtl8192fe bench_mgmt_ack_on_reclaim=1" > /etc/modules.d/99-rtl8192fe-ack
   echo 1 > /sys/module/rtl8192fe/parameters/bench_mgmt_ack_on_reclaim
```

---

## Part 3 — Normal Updates, Resets & OEM Recovery Restore

### Normal OpenWrt Updates & Resets
- **Normal Reboots / Power Loss**: Boots directly from Bank-0 SquashFS (`ubi_k0` + `ubi_r0` + `rootfs_data`) with all settings and calibration preserved.
- **Future OpenWrt Updates**: Use standard `sysupgrade` via LuCI (`System → Backup / Flash Firmware`) or SSH (`sysupgrade /tmp/new-squashfs-sysupgrade.bin`).
- **Factory Reset (Stays OpenWrt)**: Hold the physical **Reset** button for **6–8 seconds** while booted (or run `firstboot -y && reboot`). Wipes `/overlay` (`rootfs_data`), reboots into Bank-0 OpenWrt, and automatically regenerates Wi-Fi calibration from intact `ubi_Config`.
- **OpenWrt Failsafe Mode**: Power-cycle and press **WPS** during the ~10s blinking-amber `preinit` LED window (`192.168.1.1` SSH with static PC IP `192.168.1.2/24`).

### How OEM Restore from Recovery Works (`http://192.168.0.1/upg`)
Because `mtd0` (`boot`) is never modified, D-Link's original U-Boot `uIP/0.9` recovery web server remains intact as your unbrickable safety net:

1. **Enter D-Link Recovery Mode**:
   - Unplug power, connect PC directly to a LAN port with static IP `192.168.0.2` (mask `255.255.255.0`).
   - **Press and hold the physical Reset button while plugging power back in** until the recovery page comes up at `http://192.168.0.1/upg`.
2. **Use a *Decrypted* `MH01` Stock Image (Not the Encrypted Distributor `.bin`)**:
   - Official D-Link `.bin` downloads are wrapped in an `aes-128-cbc` distributor container (`dec_fw.sh` / `split_tool` in community tooling). **U-Boot `/upg` rejects the encrypted distributor wrapper.**
   - `/upg` accepts the **unencrypted `MH01` record stream** (for example, decrypted stock `1.06.10`: `16`-byte header + three `80`-byte `icksum`-checked `mydlink`/`kernel`/`rootfs` records with ROM ID `DLK6E7001001` + `256`-byte trailer).
3. **What `/upg` Does**:
   - U-Boot recovery mode 13 writes **both** kernel/root bank pairs (`ubi_k0`/`ubi_r0` and `ubi_k1`/`ubi_r1`) and sets `sw_tryactive=0`, restoring stock OEM `1.06.10`.
   - Wait for the router to reboot, switch your PC back to DHCP (`192.168.0.x`), and verify the normal D-Link login UI loads at `http://192.168.0.1/` (upload completion alone does not prove boot).

---

## Current Qualification Notes (Build `ffdc7fdbf30f` + `b28a1283` `initramfs`)
- **Bench-verified working**: Permanent Bank-0 SquashFS boot, cold power-cycle, DHCP, `firstboot` + physical Reset persistence, on-router `ubi_Config` calibration extraction, `5 GHz` AP+STA (`rtw89_8852ae`), `2.4 GHz` AP (`rtl8192fe` with `bench_mgmt_ack_on_reclaim=1`, client join + DHCP + internet), `r15-logger` / `r15-crashlog` (`stat` fix, 0 crashes), wired `lan1`–`lan3` + NAT, and OpenWrt `preinit` failsafe.
- **Owner-tested operating modes**: Native OpenWrt downstream router/AP, wireless repeater mode, wired repeater mode, and adblocking.
