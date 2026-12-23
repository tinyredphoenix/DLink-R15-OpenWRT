# D-Link R15 (Rev A1) — Complete OEM-to-OpenWrt Install, Wi-Fi & Recovery Guide (Human & AI)

> [!CAUTION]
> **Read Before Flashing**
> - **Unofficial, experimental firmware:** Not endorsed by or affiliated with OpenWrt or D-Link. Provided **as-is** with **no warranty or liability** — you are solely responsible for your hardware, backups, and recovery.
> - **Never** upload OpenWrt `.bin` images into the D-Link OEM Web UI (`Management > Upgrade`) or the U-Boot `/upg` recovery page.
> - **Never** overwrite `mtd0` (`boot`), `mtd3`/`mtd4` (`Config0`/`Config1`), `mtd6` (`ODM`), or `ubi_Config`. `ODM` stores factory MACs and `ubi_Config` stores your device's unique Wi-Fi calibration (`config_hs.xml`).
> - **Use wired Ethernet only** (`WAN` cable unplugged) until installation completes.

---

## Required Files

Check the [Release Inventory](releases/README.md) (or download from [GitHub Releases](https://github.com/tinyredphoenix/DLink-R15-OpenWRT/releases)):

1. **Official Stock D-Link OEM `1.06.10` Firmware** *(only if you are not already on OEM `1.06.10` or want an offline recovery copy)*:
   - Download `R15_REVA_FIRMWARE_v1.06.10.zip` from [D-Link Support](https://support.dlink.com/ProductInfo.aspx?m=R15) (direct ZIP SHA-256: `408558574f0b51ade27901261ff2936ef73626f7f42f3dace3af27b259c7e87a`).
2. **Stage 1 — Bridge Image (`initramfs`, strictly `< 6 MiB` / `6,291,456` B, from `b28a1283`)**:
   - [`releases/r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin`](releases/r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin)
   - Size: `5,329,138` B · SHA-256: `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36` · MD5: `46f93d0e734805c710be96c02fb6fe18`
3. **Stage 2 — Release Image (Permanent Bank-0 SquashFS + Kernel, from `ffdc7fdbf30f`)**:
   - [`releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin`](releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin)
   - Size: `9,543,937` B · SHA-256: `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd`

Verify both OpenWrt image checksums on your PC first:
```sh
shasum -a 256 openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
```
*(Already on native Bank-0 OpenWrt `b28a1283`? Skip Steps 0–3 and flash only `squashfs-sysupgrade.bin` via LuCI `System → Backup / Flash Firmware` or `sysupgrade /tmp/sysupgrade.bin`, then apply Step 5.)*

---

## Part 1 — For Humans (Step-by-Step Walkthrough)

### Step 0: Check / Move to OEM Firmware `1.06.10`
Our verified installation entry point starts on **D-Link R15 Rev A1** running **OEM `1.06.10`** (`atsq.txt` Telnet trigger works on `1.06.10`; newer OEM firmware versions such as `1.20+` are unverified and may disable `/atsq.txt`).

1. Confirm the sticker under your router says **Model: R15**, **H/W Ver.: A1**.
2. Connect your PC directly to a **LAN** port (`1`/`2`/`3`) with an Ethernet cable, **unplug the WAN cable**, and open `http://192.168.0.1/` in your browser.
3. Log in and check **Management → Upgrade** to see your current firmware version:
   - If it is already **`1.06.10`**, proceed to Step 1.
   - If you are on a different OEM version, upload the official `1.06.10` firmware `.bin` (or follow [Part 3 — OEM `/upg` Recovery](#part-3--last-resort-d-link-recovery-upg--decrypting-oem-images) if OEM Web UI rejects downgrades) and verify it boots cleanly at `1.06.10`.

### Step 1: Open the OEM Diagnostic Telnet Shell (Within 300s of Boot)
1. Power-cycle the router (unplug power, wait 5 seconds, plug power back in) and wait ~35–45 seconds until `http://192.168.0.1/` responds.
2. Open your PC's terminal (**macOS Terminal**, **Linux terminal**, or **Windows PowerShell/CMD**) and run within the **first 300 seconds (5 minutes)** of router uptime:
   ```sh
   curl -i http://192.168.0.1/atsq.txt
   ```
   - Expected response: `HTTP/1.1 200 OK` (this starts `telnetd` on port `23`). If you get `404 Not Found`, the 300-second window expired — reboot the router and run `curl` again right after it comes up.
3. Connect to the router's OEM shell from your PC terminal:
   ```sh
   telnet 192.168.0.1
   ```
   *(On macOS/Windows if `telnet` isn't installed, use `brew install telnet`, PuTTY in Telnet mode to `192.168.0.1:23`, or Python.)*
   Log in with username **`admin`** and your **router Web UI admin password**.

### Step 2: Back Up Every Partition, Calibration & OEM Decryption Keys (Mandatory)
Keep all backups **strictly private and offline** (`chmod 600`) — they contain your unit's MAC addresses, factory Wi-Fi calibration, and recovery keys.

1. In the **OEM Telnet session**, inspect your active bank and partition layout:
   ```sh
   fw_printenv sw_commit sw_active sw_tryactive
   cat /proc/cmdline
   cat /proc/mtd
   grep -H . /sys/class/ubi/ubi0_*/name
   ```
   Verify `cat /proc/cmdline` shows `root=31:9` (OEM booted on Bank 0 `ubi_r0`) and `ubi0_3` is `ubi_k1`.
2. Transfer **every** critical item to a local backup directory on your PC (for example, run `nc -l 9001 > file.bin` in a second PC terminal and `nc <PC_IP> 9001 < /dev/...` in Telnet, or use HTTP/FTP/tftp):
   - **Raw MTD partitions**: `mtd0` (`boot`), `mtd1` (`env`), `mtd2` (`env2`), `mtd3` (`Config0`), `mtd4` (`Config1`), `mtd6` (`ODM`), `mtd7` (`all` full NAND span). *(Note: `mtd0` uses non-standard OOB layout; if OEM `nanddump` errors on `mtd0`/`mtd6`, dump `/dev/mtd0ro`–`/dev/mtd6ro` once booted into OpenWrt `initramfs` in Step 4.)*
   - **UBI volumes**: `ubi_k0` (`ubi0_1`), `ubi_r0` (`ubi0_2`), `ubi_k1` (`ubi0_3`), `ubi_r1` (`ubi0_4`), `ubi_Config` (`ubi0_5`), `ubi_mydlink` (`ubi0_6`), `ubi_app` (`ubi0_7`).
   - **Factory XML config**: `/var/config/config_hs.xml`.
   - **OEM Firmware Decryption Keys (CRITICAL FOR LAST-RESORT RECOVERY!)**: Back up `/tmp/fota/Key.firmware` and `/tmp/fota/Key.pub`! While OEM is booted, `commander` automatically extracts these keys into `/tmp/fota/`. Saving `Key.firmware` now lets you decrypt official D-Link `.bin` images offline later with [`tools/prepare-oem-recovery.py`](tools/prepare-oem-recovery.py) if you ever need `/upg` unbricking!
3. Check `ls -lh` and `shasum -a 256` on every saved backup file before continuing.

### Step 3: Flash the Bridge Image (`initramfs`) to Inactive Bank 1 (`ubi_k1`)
Check `/proc/cmdline` from Step 2:
- If `root=31:9` (Bank 0 `ubi_r0` mounted as `/`), flash the bridge to **Bank 1 (`ubi_k1` = `/dev/ubi0_3`)** and use **`sw_tryactive 1`**.
- *(If OEM is running on Bank 1 `root=31:11`, target `ubi_k0` `/dev/ubi0_1` and use `sw_tryactive 0`.)*

1. On your **PC terminal**, `cd` into the folder containing the verified bridge file and start a temporary HTTP server (replace `<PC_IP>` with your PC's wired IP, usually `192.168.0.2` or whatever `192.168.0.x` DHCP gave you):
   ```sh
   python3 -m http.server 8000 --bind <PC_IP>
   ```
2. Back in the **OEM Telnet shell**, download the bridge image, confirm exact size (`5,329,138` bytes, strictly `< 6 MiB`), write it to the unmounted `ubi_k1` volume, and verify flash readback MD5 **before** changing boot selectors:
   ```sh
   wget -O /tmp/initramfs.bin http://<PC_IP>:8000/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin
   wc -c /tmp/initramfs.bin
   md5sum /tmp/initramfs.bin         # Must be 46f93d0e734805c710be96c02fb6fe18

   cat /sys/class/ubi/ubi0_3/name    # Must print: ubi_k1
   ubiupdatevol /dev/ubi0_3 /tmp/initramfs.bin
   head -c 5329138 /dev/ubi0_3 | md5sum
   ```
3. **Stop if the readback MD5 does not match!** Only if readback equals `46f93d0e734805c710be96c02fb6fe18`, arm a one-shot boot to the bridge and reboot:
   ```sh
   fw_setenv sw_tryactive 1
   fw_printenv sw_commit sw_tryactive
   reboot
   ```
   *(Stop the `python3 -m http.server` on your PC with `Ctrl+C`.)*

### Step 4: Connect via SSH and Flash Permanent Bank-0 OpenWrt (`ffdc7fdbf30f`)
The router is now booting OpenWrt `6.18.64` entirely in RAM from the bridge image (~45 seconds until the power LED turns **solid white**). Notice: **`telnet` is gone — from here onward you use SSH on your PC terminal!**

1. **Set a temporary static IP on your PC's wired Ethernet adapter**:
   - In `initramfs` bridge mode, set your PC's wired Ethernet IPv4 manually to **`192.168.1.2`**, subnet mask **`255.255.255.0`** (in case DHCP is not active in the RAM stage).
   - **macOS**: *System Settings → Network → USB/Ethernet → Configure IPv4: Manually → IP `192.168.1.2`, Mask `255.255.255.0`*.
   - **Windows**: *Settings / Network Connections → IPv4 Properties → `192.168.1.2` / `255.255.255.0`*.
   - **Linux**: `sudo ip addr replace 192.168.1.2/24 dev <iface>`.
2. Open your **PC terminal** (macOS Terminal / Linux shell / Windows PowerShell) and connect via SSH to the router at `192.168.1.1`:
   ```sh
   ssh root@192.168.1.1
   ```
   *(There is no password yet — if prompted to accept the host key, type `yes` and press Enter.)*
3. Inside the **router SSH shell**, confirm `mtd5` (`ubi_device`) is writable (`0x400`) and check selectors:
   ```sh
   cat /sys/class/mtd/mtd5/name /sys/class/mtd/mtd5/flags   # Must show ubi_device and 0x400
   fw_printenv sw_commit sw_active sw_tryactive
   ```
   *(If you couldn't dump raw `mtd0`/`mtd6` earlier in Step 2, you can dump `/dev/mtd0ro` and `/dev/mtd6ro` from here over `ssh` first.)*
4. On a **local PC terminal** (in the folder holding `ffdc7fdbf30f`), stream the release `squashfs-sysupgrade.bin` over SSH into `/tmp/sysupgrade.bin`:
   ```sh
   ssh root@192.168.1.1 'cat > /tmp/sysupgrade.bin' < openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin
   ```
5. Back in the **router SSH shell**, verify exact SHA-256, run `sysupgrade -T`, and permanently flash Bank 0 (`sysupgrade -n`):
   ```sh
   sha256sum /tmp/sysupgrade.bin
   # Must match: 19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd
   sysupgrade -T /tmp/sysupgrade.bin
   sysupgrade -n /tmp/sysupgrade.bin
   ```
   Wait ~60–75 seconds for the router to flash Bank 0 and reboot (power LED turns **solid white**).
6. Switch your PC's wired Ethernet back to **Automatic / DHCP** (`192.168.1.x`). Open a terminal, SSH into `ssh root@192.168.1.1`, and verify permanent Bank-0 OpenWrt + self-calibration:
   ```sh
   ubus call system board
   cat /proc/cmdline          # Should show: root=/dev/ubiblock0_2
   fw_printenv sw_commit      # If 1 instead of 0, run: fw_setenv sw_commit 0 && fw_setenv sw_tryactive 2
   ls -l /lib/firmware/rtw89/r15-8852ae-efuse.bin /lib/firmware/rtlwifi/r15-8192fe-cal.bin
   ```
   Both calibration files (`1536` B and `124` B) must exist — `r15-calibration` generated them automatically from your untouched `ubi_Config`.

### Step 5: Enable Wi-Fi & Make Everything Persistent Across Reboots
> [!IMPORTANT]
> On a clean OpenWrt install (and after any factory reset), **both Wi-Fi radios are DISABLED (`option disabled '1'`)** and have default OpenWrt placeholder settings. In addition, on build `ffdc7fdbf30f`, the 2.4 GHz `rtl8192fe` management-ACK fix (`bench_mgmt_ack_on_reclaim`) defaults to `0` (`N`) unless persisted in `/etc/modules.d/`.

1. **First — Set your root password and apply the persistent 2.4 GHz ACK fix (in router SSH):**
   ```sh
   passwd   # Set a strong router admin password (protects SSH and LuCI)

   # REQUIRED on ffdc7fdbf30f so 2.4 GHz AP clients can join across every reboot:
   echo "options rtl8192fe bench_mgmt_ack_on_reclaim=1" > /etc/modules.d/99-rtl8192fe-ack
   echo 1 > /sys/module/rtl8192fe/parameters/bench_mgmt_ack_on_reclaim
   ```
   *(If you ever perform a `firstboot` or physical Reset later, remember `/overlay` is wiped so you must re-run that `echo "options rtl8192fe ..."` line afterward.)*

2. **Second — Enable & persist Wi-Fi across reboots (choose LuCI Web UI OR SSH CLI):**
   - **Option A: Via LuCI Web UI (Easiest)**:
     1. Open `http://192.168.1.1/` in your browser and log in as `root`.
     2. Go to **Network → Wireless**.
     3. You will see both radios (`radio0` / 2.4 GHz and `radio1` / 5 GHz, or vice versa depending on PCI probe order). Click **Edit** on each SSID:
        - Set **ESSID** (network name) and **Wireless Security** (`WPA2-PSK` or `WPA3-SAE` + your password).
        - Under **Advanced Settings / General Setup**, set your **Country Code** (e.g., `IN`, `US`, `DE`) and channel width (`20`/`40` MHz for 2.4 GHz, `80` MHz for 5 GHz).
        - Click **Save**, then click the **Enable** button on each radio.
     4. Click **Save & Apply** at the bottom so settings are committed to `/overlay` flash persistently!
   - **Option B: Via SSH CLI**:
     ```sh
     # Inspect which radio is 2.4 GHz (hwmode/band 2g) and 5 GHz (band 5g)
     uci show wireless

     # Enable both radios, set your country code, SSID, and WPA2-PSK key persistently
     uci set wireless.radio0.disabled='0'
     uci set wireless.radio1.disabled='0'
     uci set wireless.radio0.country='IN'
     uci set wireless.radio1.country='IN'
     uci set wireless.default_radio0.ssid='MyR15-WiFi'
     uci set wireless.default_radio0.encryption='psk2'
     uci set wireless.default_radio0.key='YOUR_STRONG_PASSPHRASE'
     uci set wireless.default_radio1.ssid='MyR15-WiFi'
     uci set wireless.default_radio1.encryption='psk2'
     uci set wireless.default_radio1.key='YOUR_STRONG_PASSPHRASE'
     uci commit wireless
     wifi reload
     ```
   Reboot once (`reboot`) and confirm both radios come back up automatically and clients can associate, receive DHCP, and reach the internet! (See [docs/NETWORK-ROLES.md](docs/NETWORK-ROLES.md) for wireless repeater / WDS, wired repeater, SQM, and VLAN configs.)

---

## Part 2 — For AI Assistants (Copy-Paste Execution Runbook)

If you want an AI coding/terminal agent on your computer to execute this installation or upgrade safely, paste this prompt:

```text
Install permanent Bank-0 OpenWrt (build ffdc7fdbf30f) on my D-Link R15 Rev A1 connected directly to my PC over wired Ethernet (WAN cable unplugged). Read INSTALL-GUIDE.md and docs/RECOVERY.md in this repository first.

Inputs:
- Stage 1 bridge initramfs (< 6 MiB): releases/r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin (SHA-256 e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36)
- Stage 2 permanent sysupgrade: releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin (SHA-256 19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd)
- OEM admin password: <YOUR_PASSWORD> (NEVER print, commit, or log credentials, MACs, serials, or calibration contents)

Strict Sequence:
1. Verify direct wired Ethernet link, active carrier, and route to 192.168.0.1 (never operate over Wi-Fi). Verify both OpenWrt image SHA-256 hashes locally.
2. Check OEM version via http://192.168.0.1/ (must be 1.06.10; if not, stop and guide the user to flash OEM 1.06.10 first). If TCP port 23 is closed, trigger http://192.168.0.1/atsq.txt (works within 300s of boot; if 404, ask user to power-cycle) and connect via Telnet with username admin.
3. Record /proc/cmdline, /proc/mtd, ubinfo -a, and fw_printenv sw_commit sw_active sw_tryactive.
4. Back up EVERYTHING to a private local backup directory (chmod 600) and verify SHA-256s: mtd0..mtd7, ubi_k0..ubi_app, /var/config/config_hs.xml, PLUS /tmp/fota/Key.firmware and /tmp/fota/Key.pub (so the user can decrypt official OEM .bin images offline with tools/prepare-oem-recovery.py later if recovery is ever needed). Dump raw mtd0/mtd6 in Step 6 if OEM nanddump fails.
5. Check /proc/cmdline to identify the UNMOUNTED kernel volume (ubi_k1 /dev/ubi0_3 if root=31:9; ubi_k0 /dev/ubi0_1 if root=31:11). NEVER touch boot (mtd0), Config0/Config1 (mtd3/mtd4), ODM (mtd6), or ubi_Config (ubi0_5).
6. Serve the initramfs bridge over wired HTTP, fetch to /tmp/initramfs.bin on router, confirm size == 5329138 (< 6291456) and MD5 == 46f93d0e734805c710be96c02fb6fe18, run ubiupdatevol on the unmounted ubi_k* volume, verify flash readback MD5 matches BEFORE setting fw_setenv sw_tryactive 1 (or 0), and reboot.
7. Set a temporary wired static IP 192.168.1.2/24 on the PC if needed and SSH to root@192.168.1.1. Verify /sys/class/mtd/mtd5/flags == 0x400. Transfer squashfs-sysupgrade.bin to /tmp/sysupgrade.bin, verify SHA-256 == 19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd, run sysupgrade -T, and run sysupgrade -n.
8. Switch PC wired adapter back to DHCP, SSH to root@192.168.1.1, confirm root=/dev/ubiblock0_2, ensure sw_commit=0 and sw_tryactive=2, confirm both auto-extracted calibration files (124 B and 1536 B), persist 2.4 GHz ACK fix (`echo "options rtl8192fe bench_mgmt_ack_on_reclaim=1" > /etc/modules.d/99-rtl8192fe-ack && echo 1 > /sys/module/rtl8192fe/parameters/bench_mgmt_ack_on_reclaim`), prompt/apply user's desired Wi-Fi SSID/password/country (remembering Wi-Fi defaults to disabled='1' in OpenWrt) and commit UCI so radios persist across reboots, then reboot once to verify persistence.
```

---

## Part 3 — Resets, Updates & Last-Resort D-Link Recovery (`/upg` + Decryption)

### Normal OpenWrt Maintenance
- **Routine OpenWrt Updates**: Download a newer `squashfs-sysupgrade.bin` and flash via LuCI (`System → Backup / Flash Firmware`) or SSH (`sysupgrade /tmp/new-squashfs-sysupgrade.bin`). Never reflash `initramfs` for updates.
- **Factory Reset (Stays OpenWrt)**: Hold the physical **Reset** button for **6–8 seconds** while OpenWrt is running (or run `firstboot -y && reboot`). Wipes `/overlay`, reboots into Bank-0 OpenWrt, and regenerates Wi-Fi calibration from `ubi_Config`. Re-enable Wi-Fi and re-create `/etc/modules.d/99-rtl8192fe-ack` afterward.
- **OpenWrt Failsafe ("Safe Mode")**: Power-cycle and press **WPS** during the ~10-second blinking-amber `preinit` LED window (`ssh root@192.168.1.1` with PC static IP `192.168.1.2/24`).

### Last-Resort OEM Recovery (`http://192.168.0.1/upg`)
Because `mtd0` (`boot`) is never modified, D-Link's factory U-Boot `uIP/0.9` emergency recovery web server stays intact as your last-resort unbrick path:

1. **Enter D-Link Recovery Mode**:
   - Unplug power, connect PC Ethernet directly to a LAN port with static IP **`192.168.0.2`**, subnet mask **`255.255.255.0`**.
   - **Press and hold the physical Reset button while plugging power back in** (keep holding ~10s) until the recovery page loads at `http://192.168.0.1/upg`.
2. **Decrypt Your Official D-Link OEM `.bin` Download First**:
   Official D-Link `.bin` downloads (`R15_REVA_FIRMWARE_v1.06.10.bin`, etc.) are wrapped in an outer `MH01` container + OpenSSL `aes-128-cbc` (`Salted__`) encryption + signature layers. **U-Boot `/upg` rejects the encrypted `.bin` with "Upgrade Failed!"** — it requires the **plaintext `HB` record stream** (`DLK6E7001001` headers for `mydlink`, `kernel`, and `rootfs`, with the `16`-byte inner `MH01` prefix and `256`-byte trailer stripped). **Validation boundary (`UNVERIFIED`):** whether `/upg` enforces the `HB` family/model/version fields or a signature beyond the framing and `icksum`s has not been reverse-engineered or tested with negative fixtures; do not assume an arbitrary well-formed `HB` stream is accepted, and do not generalize R15 behavior to G416/G415 without board-specific recovery qualification.

   - **Method A (Offline on your PC, using `Key.firmware` backed up in Step 2)**:
     Run our repository helper [`tools/prepare-oem-recovery.py`](tools/prepare-oem-recovery.py), which parses the `MH01` containers, runs `openssl aes-128-cbc -d -md sha256`, strips the `16`-byte prefix and `256`-byte trailer, and verifies all `DLK6E7001001` `HB` record `icksum`s:
     ```sh
     python3 tools/prepare-oem-recovery.py \
       R15_REVA_FIRMWARE_v1.06.10.bin \
       /path/to/private-backup/Key.firmware \
       R15-A1-1.06.10-upg-recovery.bin
     ```
   - **Method B (Directly inside the OEM Telnet shell during Step 2, before flashing OpenWrt)**:
     While stock OEM is running, `/usr/bin/dec_fw.sh` and `/tmp/fota/Key.firmware` are already on the router:
     ```sh
     # On OEM router (copy R15_REVA_FIRMWARE_v1.06.10.bin to /tmp/oem.bin first):
     cd /tmp && /usr/bin/dec_fw.sh /tmp/oem.bin /tmp/fota /tmp
     # Pull /tmp/FW.bin back to your PC, then strip the 16-byte MH01 prefix and 256-byte trailer:
     python3 -c 'd=open("FW.bin","rb").read(); open("R15-A1-1.06.10-upg-recovery.bin","wb").write(d[16:-256])'
     ```
3. **Upload & Wait**:
   - Upload `R15-A1-1.06.10-upg-recovery.bin` at `http://192.168.0.1/upg`.
   - U-Boot recovery mode 13 writes **both** kernel/root bank pairs (`ubi_k0`/`ubi_r0` and `ubi_k1`/`ubi_r1`) and sets `sw_tryactive=0`, restoring stock OEM `1.06.10`. Note that the browser upload connection may reset while the router reboots; wait ~90 seconds, switch your PC back to DHCP (`192.168.0.x`), and verify the normal D-Link login UI comes up at `http://192.168.0.1/`.
