# Porting Guide for Other Realtek `RTL8198D` / `rtl960x` Routers

Use this repeatable sequence when bringing up another `RTL8198D` (`rtl960x`) dual-band board on upstream OpenWrt (`Linux 6.18+`).

## 1. UART Access & Full Raw Backups First

1. Locate `TX`, `RX`, and `GND` (`3.3V` TTL, `115200 8N1`). Confirm continuity and voltage with a multimeter before connecting.
2. Boot stock firmware or interrupt U-Boot (`printenv`), inspect `mtdparts`, `sw_commit`, `sw_active`, `sw_tryactive`, and `fl_kernel_sz`.
3. Dump **every** flash partition (`nanddump -n -o` raw+OOB on preloader/boot and full NAND; logical read-only dumps on `Config*`, `ODM`, and UBI volumes). Store hashes offline.

## 2. Minimal DTS + `< 6 MiB` `initramfs` Probe

1. Copy an existing `rtl960x` DTS (such as [rtl8198d_dlink_r15-a1.dts](../openwrt-overlay/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts)) and initially mark all factory/OEM/boot MTD partitions `read-only;`.
2. Strip the `initramfs` config carefully so the compressed kernel+initramfs stays strictly beneath the U-Boot kernel cap (`fl_kernel_sz`, commonly `6144k`).
3. Keep `sw_commit` pointed at OEM and boot your test image via Bank 0 (`sw_tryactive=0`) so hardware watchdog resets always fall back cleanly.

## 3. Hardware Verification Order (`UNVERIFIED` -> `VERIFIED`)

1. **Watchdog fallback test (`Step 0`):** Force a panic (`kernel.panic=0`, `sysrq c`), verify hardware watchdog resets back to OEM, and confirm you can re-arm `sw_tryactive=0`.
2. **SPI-NAND & BCH ECC:** Confirm chip ID (`0xc2:0x12`, etc.), page size (`2048 B`), OOB size (`64 B` vs `128 B`), and zero `-74` ECC errors across all readable partitions.
3. **Ethernet / DSA Switch:** Verify port-to-phy mapping (`0..3` -> `lan1..lan3`/`wan`) against stock `dev_port_mapping`, link negotiation, UDP `netconsole`, and wired soak before testing Gigabit (`iperf3`).
4. **PCIe Root Complexes (`RC0` / `RC1`):** Verify `reset-gpios` (`PERST#`), `pcieport` AER error counters (`TOTAL_ERR_* == 0`), L1/L2 `dma_map_single` cache coherency, and real hardware INTx delivery.
5. **Wi-Fi Calibration (`5 GHz` `rtw89` / `2.4 GHz`):** Never guess RFE, `xcap`, thermal, or TSSI tables. Trace stock probe/up MMIO writes or inspect `config_hs.xml` / OTP eFuse, bind MACs from `ODM` via `fixed-layout` NVMEM, and verify with `sparse` (`C=2 CF=-D__CHECK_ENDIAN__`) on big-endian MIPS32.
6. **Persistent `squashfs` + `sysupgrade`:** Move rootfs into `ubi_r0` (`ubi.block` + `ubiblock`) only after Wi-Fi/wired basics work, and gate permanent `sw_commit` changes behind a mid-write power-cut recovery test.

## 4. Reusing This Port on Related Boards (e.g., D-Link G416 / G415, Refs #4)

- **2.4 GHz `rtl8192fe` (`10ec:818c`):** Reuse [openwrt-overlay/rtl8192fe/](../openwrt-overlay/rtl8192fe/README.md) with a board-generated `124 B` `r15-8192fe-cal.bin` (`R15C` format). If your board's `ODM` partition does not store the factory MAC at the R15 offset (`0x82`), supply a board-specific DT/MAC binding rather than altering R15's strict `ODM` check.
- **5 GHz `rtw89` (`RTL8852AE`):** Reuse [900-wifi-rtw89-efuse-nvmem-overlay.patch](../openwrt-overlay/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch) and [r15-efuse-nvmem](../openwrt-overlay/efuse-nvmem/r15_efuse_nvmem.c) to supply the board-gated, fail-closed `1,536 B` logical eFuse overlay when silicon OTP is blank.
- **U-Boot `/upg` plaintext `HB` recovery (R15 A1 only):** On R15 A1, U-Boot `/upg` **accepts** the plaintext `HB` record stream (`DLK6E7001001` headers with the `16`-byte inner `MH01` prefix and `256`-byte trailer stripped). See [tools/prepare-oem-recovery.py](../tools/prepare-oem-recovery.py) and [INSTALL-GUIDE.md](../INSTALL-GUIDE.md#last-resort-oem-recovery-http19216801upg). **Validation boundary (`UNVERIFIED`):** whether `/upg` enforces family/model/version fields or a signature beyond the `HB` framing and `icksum`s has not been reverse-engineered or tested with negative fixtures; do not assume an arbitrary well-formed `HB` stream is accepted, and do not generalize R15 behavior to G416/G415 without board-specific recovery qualification. This repository does not redistribute vendor `csmanuds` binaries or sources.
- **Hardware verification boundary:** Community reports on D-Link G416 A1 are tracked in Issue `#4`; G416 hardware verification in this repository is **NOT RUN**.
