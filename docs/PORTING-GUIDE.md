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
