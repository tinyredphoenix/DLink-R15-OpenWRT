# D-Link R15 A1 (`R15-A1-Bench`) — Live Stock Telnet Baseline

- **Captured UTC**: `2026-12-04T16:52:14Z`
- **Access Method**: Wired Ethernet (`en6`, `100baseTX <full-duplex>`, `192.168.0.122/24`) → `GET http://192.168.0.1/atsq.txt` (`HTTP 200`) → diagnostic `telnetd` (`192.168.0.1:23`, read-only)
- **Privacy**: Credentials, MAC addresses, SSIDs, calibration contents, and serial numbers omitted.

## 1. Identity & Boot State
- **Model / Revision / OEM Firmware** (via `/DHMAPI/` `GetDeviceSettings`): `D-Link` `R15`, Hardware `A1`, Firmware `1.06.10` (`FirmwareVariant: Default`)
- **Kernel**: `Linux 4.4.140 #8 SMP Thu Aug 11 15:55:14 CST 2022 mips`
- **`/etc/version`**: `V4.0.0-220811 -- Thu 11 Aug 2022 03:54:52 PM CST`
- **`/proc/cmdline`**:
  `console=ttyS0,115200 ubi.mtd=5 root=31:9 rootfs=squashfs mtdparts=spinand:1M(boot),128K@1M(env),128K(env2),512K(Config0),512K(Config1),126080K(ubi_device),128K(ODM)`
- **U-Boot Selectors (`fw_printenv`)**:
  - `sw_commit=0`
  - `sw_active=0`
  - `sw_tryactive=2`
  - Note: `/etc/fw_env.config` is absent on OEM; `/usr/bin/fw_printenv`, `/usr/bin/ubinfo`, `/usr/bin/nanddump`, and `/usr/bin/hexdump` are present.
- **Active Root**: Bank 0 (`ubi_r0` / `mtd9`, SquashFS `ro` at `/`). Bank 1 (`ubi_k1` / `ubi_r1`) is unmounted.

## 2. MTD Partitions (`/proc/mtd`)
| Device | Size | Erasesize | Name | Notes |
|---|---|---|---|---|
| `mtd0` | `00100000` (1 MiB) | `00020000` | `boot` | Preloader + U-Boot; never overwrite |
| `mtd1` | `00020000` (128 KiB) | `00020000` | `env` | U-Boot env |
| `mtd2` | `00020000` (128 KiB) | `00020000` | `env2` | Redundant U-Boot env |
| `mtd3` | `00080000` (512 KiB) | `00020000` | `Config0` | Protected OEM config |
| `mtd4` | `00080000` (512 KiB) | `00020000` | `Config1` | Protected OEM config |
| `mtd5` | `07b20000` (123.125 MiB) | `00020000` | `ubi_device` | Main UBI MTD |
| `mtd6` | `00020000` (128 KiB) | `00020000` | `ODM` | Factory MAC storage (`0x82`) |
| `mtd7` | `07d80000` (125.5 MiB) | `00020000` | `all` | Full SPI-NAND span |
| `mtd8` | `00a0d000` | `0001f000` | `ubi_k0` | Gluebi (`ubi0_1`) |
| `mtd9` | `0231e000` | `0001f000` | `ubi_r0` | Gluebi (`ubi0_2`) |
| `mtd10` | `00a0d000` | `0001f000` | `ubi_k1` | Gluebi (`ubi0_3`) |
| `mtd11` | `0231e000` | `0001f000` | `ubi_r1` | Gluebi (`ubi0_4`) |
| `mtd12` | `00516000` | `0001f000` | `ubi_Config` | Gluebi (`ubi0_5`) |
| `mtd13` | `00307000` | `0001f000` | `ubi_mydlink` | Gluebi (`ubi0_6`) |
| `mtd14` | `00e0c000` | `0001f000` | `ubi_app` | Gluebi (`ubi0_7`) |

## 3. UBI Geometry (`ubinfo -a`)
- **Device**: `ubi0` (`mtd5`), LEB size `126,976` B (`124.0 KiB`), min I/O `2048` B
- **Total LEBs**: `985` (`125,071,360` B / `119.3 MiB`)
- **Available LEBs**: `32` (`4,063,232` B / `3.9 MiB`)
- **Bad PEBs**: `0`, **Reserved PEBs**: `20`, **Max EC**: `90`
- **Volumes** (all `dynamic`, `alignment: 1`, `corrupted: 0`, `upd_marker: 0`):
  - `ubi0_1` (`ubi_k0`): `83` LEBs (`10,539,008` B / `10.1 MiB`)
  - `ubi0_2` (`ubi_r0`): `290` LEBs (`36,823,040` B / `35.1 MiB`)
  - `ubi0_3` (`ubi_k1`): `83` LEBs (`10,539,008` B / `10.1 MiB`)
  - `ubi0_4` (`ubi_r1`): `290` LEBs (`36,823,040` B / `35.1 MiB`)
  - `ubi0_5` (`ubi_Config`): `42` LEBs (`5,332,992` B / `5.1 MiB`) — mounted at `/var/config` (`ubifs rw`), contains `/var/config/config_hs.xml` (`94,344` B)
  - `ubi0_6` (`ubi_mydlink`): `25` LEBs (`3,174,400` B / `3.0 MiB`)
  - `ubi0_7` (`ubi_app`): `116` LEBs (`14,729,216` B / `14.0 MiB`) — mounted at `/var/app` (`ubifs rw`)

## 4. Switch Ports & Unverified Items
- **Switch Carrier (`/proc/rtl8686gmac/dev_port_mapping`)**: `WAN PORT 5, CPU PORT 9`; `Port2` (`eth0.3`) `status: 1` (wired Mac `en6`); `Port0` (`eth0.5`), `Port1` (`eth0.4`), and WAN `Port5` (`nas0`) `status: 0`.
- **`ODM` (`mtd6`) MAC Parity**: `UNKNOWN` (`dd`/`hexdump` read on `/dev/mtd6ro` returned `ODM_BASE_READ=FAILED`; `nanddump -n -o` not yet run).
