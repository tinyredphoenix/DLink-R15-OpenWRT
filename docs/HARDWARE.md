# D-Link R15 A1 Hardware Reference

> Do not assume undocumented register offsets or pinouts. Every entry below is marked with its verification source.

## 1. System Overview (`VERIFIED`)

| Component | Details | Source |
|---|---|---|
| **Model** | D-Link EAGLE PRO AI R15 Rev A1 (`dlink,r15-a1`) | Device label & stock firmware |
| **SoC** | Realtek `RTL9607C` subtype `1A` rev A (`6537`) / `RTL8198D` (`realtek,rtl960x`) | `/proc/cpuinfo` & Linux `6.18` boot log |
| **CPU / Clocks** | 4x MIPS `24Kc` @ `900 MHz`, Memory `600 MHz`, LXB `200 MHz` | Linux `6.18` boot log |
| **RAM** | `256 MB` DDR | Boot & `/proc/meminfo` |
| **Flash** | `Macronix` `128 MiB` SPI-NAND (`0xc2:0x12`, `2048 B` page, `64 B` physical OOB, `128 KiB` eraseblock, 6-bit/512 B BCH ECC) | Linux `6.18` `spi-nand` + `ecc0` probe |
| **Switch / Ethernet** | `rtl960x-gmac` (`eth0`) + `rtl960x-switch` DSA (`lan1`, `lan2`, `lan3`, `wan` on ports `0..3`) | DTS & live `6.18` `ip link` |
| **5 GHz Radio** | PCIe RC0 `0000:00:01.0` -> Realtek `10ec:8852` (`RTL8852AE`), `5.0 GT/s x1`, `RFE 50` (iFEM), MIPS GIC IRQ `56` | `lspci`, `/proc/interrupts`, `rtw89` probe |
| **2.4 GHz Radio** | PCIe RC1 `0001:00:01.0` -> Realtek `10ec:818c` (`RTL8192FE` B-cut, TSMC, `2T2R`, LDO, `25 MHz` XTAL), `2.5 GT/s x1`, `RFE 3`, MIPS GIC IRQ `57` (silicon eFuse unprogrammed for RF/MAC -> uses `config_hs.xml` + `ODM`) | `lspci`, `/proc/interrupts`, live `512 B` eFuse scan, `rtl8192fe.ko` probe |
| **Watchdog** | `realtek-otto-wdt` (`0x18003200` / `0xB8003200`), `30s` timeout, hardware reset verified | Linux `6.18` panic fallback test |

## 2. PCIe Topology (`VERIFIED`)

| Root Complex | Host Cfg / Dev Cfg | MMIO Window | Reset GPIO | Device | GIC HW IRQ |
|---|---|---|---|---|---|
| `&pcie0` (`RC0`) | `0x18B20000` / `0x18B30000` (`KSEG1` `0xB8B2...`) | `0x1a000000` | `gpio1 8` (GPIO 40) | `10ec:8852` (`RTL8852AE`) | `56` |
| `&pcie1` (`RC1`) | `0x18B00000` / `0x18B10000` (`KSEG1` `0xB8B0...`) | `0x19000000` | `gpio1 7` (GPIO 39) | `10ec:818c` (`RTL8192FE`) | `57` |

## 3. SPI-NAND Flash Partitions (`VERIFIED` in Linux `6.18`)

| MTD | Offset / Size | Label | Permissions in `6.18` DTS | Notes |
|---|---|---|---|---|
| `mtd0` | `0x0000000` / `1 MiB` | `boot` | **`read-only`** | Preloader + U-Boot; **NEVER overwrite** (requires raw OOB `nanddump -n -o` to back up) |
| `mtd1` | `0x0100000` / `128 KiB` | `u-boot-env` | `rw` (`fw_setenv` only for `sw_tryactive`) | Redundant env (`0x0 0x20000 0x20000`) |
| `mtd2` | `0x0120000` / `128 KiB` | `u-boot-env2` | `rw` | Redundant mirror of `u-boot-env` |
| `mtd3` | `0x0140000` / `512 KiB` | `Config0` | **`read-only`** | OEM config bank 0 — **NEVER write** |
| `mtd4` | `0x01c0000` / `512 KiB` | `Config1` | **`read-only`** | OEM config bank 1 — **NEVER write** |
| `mtd5` | `0x0240000` / `123.125 MiB` (`0x7b20000`) | `ubi_device` | UBI container | Houses `ubi_k0`, `ubi_r0` (test bank), `ubi_k1`, `ubi_r1` (OEM bank — **do not touch**), `ubi_Config` |
| `mtd6` | `0x7d60000` / `128 KiB` | `ODM` | **`read-only`** | Factory `mac-base` at offset `0x82` (`6` bytes); **NEVER write** |

## 4. Dual-Bank U-Boot Boot Contract (`VERIFIED`)

Key environment variables controlling safe dual-bank booting:
- `fl_kernel_sz=0x600000`: **`6 MiB` (`6,291,456 B`) hard cap** enforced by `ubi read ${freeAddr} ubi_k0 ${fl_kernel_sz}`. Any kernel/initramfs in `ubi_k0` exceeding `6 MiB` will fail or truncate at boot.
- `boot_by_tryactive`: When `sw_tryactive=0`, U-Boot **resets `sw_tryactive=2` immediately**, writes `sw_active=0`, runs `saveenv`, enables hardware watchdog (`mw b8003268 e7c00000`), and executes `ub0` (`ubi_k0`).
- `boot_by_commit`: On subsequent boots (or watchdog/panic reset before re-arming `sw_tryactive`), `sw_tryactive == 2` triggers `boot_by_commit` using `sw_commit`. The historical fallback used a known-good OEM Bank 1 with the selector transition persisted and `sw_commit=1`; this is not a guarantee for every failure or for `sw_commit=0`.

## 5. GPIOs (`VERIFIED` on live hardware & in DTS)

| Function | Controller & Pin | Polarity | DTS Node |
|---|---|---|---|
| Power LED (White) | `gpio1 4` | Active Low | `power_white` (`white:power`) |
| Power LED (Amber) | `gpio0 6` | Active Low | `power_orange` (`amber:power`) |
| Internet LED (White) | `gpio0 8` | Active Low | `internet_white` (`white:wan`) |
| Internet LED (Amber) | `gpio0 9` | Active Low | `internet_orange` (`amber:wan`) |
| 2.4 GHz Wi-Fi LED (White) | `gpio0 20` | Active Low | `wlan2g_white` (`white:wlan-2ghz`) |
| 5 GHz Wi-Fi LED (White) | `gpio0 21` | Active Low | `wlan5g_white` (`white:wlan-5ghz`) |
| WPS Button | `gpio1 2` | Active Low | `keys/wps` (`KEY_WPS_BUTTON`) |
| Reset Button | `gpio1 5` | Active Low | `keys/reset` (`KEY_RESTART`) |
| PCIe RC0 PERST# | `gpio1 8` | Active Low (`reset-gpios`) | `&pcie0` |
| PCIe RC1 PERST# | `gpio1 7` | Active Low (`reset-gpios`) | `&pcie1` |

*The four physical indicators were visually confirmed on older builds; the current runtime policy has not been qualified on the candidate image.*

### Runtime uplink and AP indicators

Power remains owned by the OpenWrt boot, upgrade and diagnostic LED paths.
The R15 LED service is the only shipped runtime writer for the WAN and WLAN indicators.
Disable that service before assigning custom UCI triggers to the same four WAN/WLAN color channels.

- **Solid white WAN:** in a routed profile, physical WAN carrier plus an active default route reported by netifd on configured `wan` or `wan6`; in a bridged/wired-repeater profile, carrier on the WAN Port in `br-lan`; in a WDS repeater, the configured `wwan_wds` station is associated in four-address mode and is in `br-lan`.
- **Solid amber WAN:** routed physical WAN carrier, but no qualifying WAN default route yet.
- **Blinking amber WAN:** no qualifying uplink or conflicting role evidence.
- **White WLAN:** a carrier-up AP on the observed channel in that band. An STA/backhaul, channel-less interface, or disabled AP does not illuminate a WLAN lamp by itself.

The uplink indication is debounced across two 5 s samples. It does **not** test external reachability, policy-rule selection, or client forwarding. `/etc/init.d/r15-led probe` reports raw observations and current LED sysfs without changing either. The service repairs trigger drift on its next poll.

## 6. Serial UART (`VERIFIED` parameters, pin header physical order `UNVERIFIED`)

- **Settings:** `115200` baud, `8N1`, `3.3V` TTL (`uart0` @ `0x18002000`, `console=ttyS0,115200`).
- **Physical header pin order (`TX`, `RX`, `GND`, `VCC`):** **UNVERIFIED** in this repo — verify `GND` (`0 Ω` to shield) and `3.3V` TX/RX with a multimeter before connecting a USB-UART adapter. Never connect `VCC`.
