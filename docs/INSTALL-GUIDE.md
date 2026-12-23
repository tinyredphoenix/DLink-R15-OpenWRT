# Install, Wi-Fi Persistence & OEM Recovery Guide — D-Link R15 A1

> [!NOTE]
> For the complete step-by-step **Human Walkthrough**, **AI Agent Runbook**, **Wi-Fi Enable & Persistence Guide**, and **OEM `.bin` Decryption Instructions**, see the primary root **[INSTALL-GUIDE.md](../INSTALL-GUIDE.md)** alongside [STATUS.md](STATUS.md) and [RECOVERY.md](RECOVERY.md).

> [!WARNING]
> Unofficial, experimental community firmware — **not** an OpenWrt or D-Link release, and uses **zero OEM `.ko` drivers**. Provided as-is with **no liability or warranty**; you are solely responsible for backups, recovery, and device risk. Never upload OpenWrt `.bin` images into the D-Link OEM Web UI or U-Boot `/upg` page.

## 1. Choose Your Starting Point

| What is running now? | What to do |
| --- | --- |
| D-Link OEM `1.06.10` (`R15 A1`) | Follow [INSTALL-GUIDE.md — Part 1](../INSTALL-GUIDE.md#part-1--for-humans-step-by-step-walkthrough): back up all partitions + `/tmp/fota/Key.firmware`, flash the `b28a1283` `initramfs` bridge to `ubi_k1`, SSH to `root@192.168.1.1`, flash `ffdc7fdbf30f` `squashfs-sysupgrade.bin`, then enable Wi-Fi and persist `/etc/modules.d/99-rtl8192fe-ack`. |
| Other D-Link OEM version (e.g., `1.20`+) | First install official stock `1.06.10` (`R15_REVA_FIRMWARE_v1.06.10.bin` from D-Link support), because the `/atsq.txt` Telnet migration flow was verified on `1.06.10`. |
| Native OpenWrt R15 A1 (`precheckv36` or newer) on Bank 0 | Flash only `openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin` (`ffdc7fdbf30f`) via LuCI (`System → Backup / Flash Firmware`) or SSH `sysupgrade`, then ensure Wi-Fi and `/etc/modules.d/99-rtl8192fe-ack` are enabled. |
| Bricked / failed OpenWrt boot (last resort, R15 A1 only) | Enter D-Link recovery at `http://192.168.0.1/upg` (hold Reset at power-on) and upload a decrypted OEM `HB` recovery stream prepared using your backed-up `Key.firmware` and [`tools/prepare-oem-recovery.py`](../tools/prepare-oem-recovery.py). Internal `/upg` validation beyond the `HB` framing and `icksum`s is **UNVERIFIED**; do not use or assume this behavior on other boards. |

## 2. Exact Verified Release Images

| Stage | File | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| **Stage 1 Bridge (`initramfs`, `< 6 MiB`)** | [`releases/r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin`](../releases/r15-a1/precheckv36/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin) | 5,329,138 | `e99cfb69f1c12bf8bb35adbdbbfb93fa66060a44bd6fdc5b616a8b18ac071b36` |
| **Stage 2 / Sysupgrade (`ffdc7fdbf30f`)** | [`releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin`](../releases/r15-a1/ffdc7fdbf30f/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin) | 9,543,937 | `19803ea95cedc39ca17e7fed6202dbe424d3da648b66f1b2a69a6acb650e2cbd` |

## 3. Essential Post-Flash Steps (Wi-Fi Disabled by Default & 2.4 GHz Persistence)

1. **Wi-Fi starts disabled (`disabled='1'`)**: After clean install or `firstboot`/physical Reset, enable `radio0`/`radio1`, set your SSID/passphrase/country in LuCI (`Network → Wireless` → **Save & Apply**) or via `uci commit wireless && wifi reload` over SSH (`ssh root@192.168.1.1`) so Wi-Fi persists across reboots.
2. **Persist the 2.4 GHz `rtl8192fe` management-ACK option on `ffdc7fdbf30f`**:
   ```sh
   echo "options rtl8192fe bench_mgmt_ack_on_reclaim=1" > /etc/modules.d/99-rtl8192fe-ack
   echo 1 > /sys/module/rtl8192fe/parameters/bench_mgmt_ack_on_reclaim
   ```
   *(Re-run after any `firstboot` / factory reset because `/overlay` is cleared.)*
3. **See [NETWORK-ROLES.md](NETWORK-ROLES.md)** for downstream router/NAT, wireless repeater (STA+AP / WDS), wired repeater, SQM/CAKE, and VLAN templates, and **[evidence/README.md](../evidence/README.md)** for full verification logs and GPL docs.
