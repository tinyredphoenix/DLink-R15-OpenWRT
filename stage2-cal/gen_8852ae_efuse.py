#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Generate a 1536-byte RTL8852AE logical eFuse overlay from a user-supplied dump.

No device-specific calibration bytes or unit MAC addresses are stored in this
script. Pass your own router's ``config_hs.xml`` extracted read-only from the
``ubi_Config`` UBI volume (e.g. via ``mount -r -t ubifs ubi0:ubi_Config`` on
the device or ``ubireader_extract_files`` on a NAND dump).
"""

import argparse
import pathlib
import sys

from r15_calibration import EFUSE_SIZE, load_xml_values, parse_hex_csv, parse_scalar, tssi_coverage, validate_efuse, write_blob


def parse_u8(vals: dict[str, str], key: str) -> int:
    parsed = parse_scalar(vals, key)
    if not 0 <= parsed < 0xFF:
        raise ValueError(f"{key}: expected byte 0..254 (0xff is the unset sentinel)")
    return parsed


def build_efuse_overlay(vals: dict[str, str], rfe_type: int) -> bytes:
    """Build a 1536-byte rtw8852a_efuse NVMEM overlay image.

    Offsets verified via GCC offsetof against upstream rtw8852a.h:
      0x222..0x22f : path_a_tssi.bw40_1s_tssi_5g[14] <- HW_5G_BW40_1S_TSSI_A
      0x24c..0x259 : path_b_tssi.bw40_1s_tssi_5g[14] <- HW_5G_BW40_1S_TSSI_B
      0x2b9        : xtal_k                           <- HW_XCAP_WLAN0_AX
      0x2ca        : rfe_type                         <- RFE package type (50 = 0x32)
      0x2cb..0x2cc : country_code                     <- leave OTP unchanged
      0x2d0        : path_a_therm                     <- HW_THERMAL_A_WLAN0
      0x2d1        : path_b_therm                     <- HW_THERMAL_B_WLAN0
      0x400..0x405 : e.mac_addr                       <- 0xff (supplied via DT ODM cell)
    """
    required = [
        "HW_5G_BW40_1S_TSSI_A",
        "HW_5G_BW40_1S_TSSI_B",
        "HW_XCAP_WLAN0_AX",
        "HW_THERMAL_A_WLAN0",
        "HW_THERMAL_B_WLAN0",
    ]
    missing = [k for k in required if k not in vals or not vals[k].strip()]
    if missing:
        raise KeyError(f"Missing required XML calibration keys: {', '.join(missing)}")

    tssi_a = parse_hex_csv(vals, "HW_5G_BW40_1S_TSSI_A", 14)
    tssi_b = parse_hex_csv(vals, "HW_5G_BW40_1S_TSSI_B", 14)
    xtal = parse_u8(vals, "HW_XCAP_WLAN0_AX")
    therm_a = parse_u8(vals, "HW_THERMAL_A_WLAN0")
    therm_b = parse_u8(vals, "HW_THERMAL_B_WLAN0")

    if not 0 <= rfe_type <= 0xFF:
        raise ValueError(f"Invalid rfe_type: {rfe_type}")
    if rfe_type == 0xFF:
        raise ValueError("Invalid rfe_type: 0xff is reserved as unset eFuse overlay sentinel")

    buf = bytearray([0xFF] * EFUSE_SIZE)
    buf[0x222:0x230] = tssi_a
    buf[0x24C:0x25A] = tssi_b
    buf[0x2B9] = xtal
    buf[0x2CA] = rfe_type
    buf[0x2D0] = therm_a
    buf[0x2D1] = therm_b
    if not all(tssi_coverage(buf)):
        raise ValueError("5 GHz eFuse requires a non-sentinel TSSI entry on each RF path")
    return bytes(buf)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Build 1536-byte RTL8852AE rtw89 NVMEM efuse overlay from router config_hs.xml."
    )
    ap.add_argument(
        "-i",
        "--input",
        required=True,
        type=pathlib.Path,
        help="Path to the unit's extracted UTF-8 config_hs.xml.",
    )
    ap.add_argument(
        "-o",
        "--output",
        default=pathlib.Path("r15-8852ae-efuse.bin"),
        type=pathlib.Path,
        help="Output binary path (default: ./r15-8852ae-efuse.bin).",
    )
    ap.add_argument(
        "--rfe",
        type=lambda x: int(x, 0),
        default=50,
        help="RFE type byte (default: 50 for D-Link R15 A1).",
    )
    ap.add_argument(
        "--allow-non-r15",
        action="store_true",
        help="Allow non-R15 laboratory RFE types (rejected by release verifier/driver).",
    )
    args = ap.parse_args()
    if not 0 <= args.rfe < 0xFF:
        ap.error(f"--rfe must be in 0..254 (0xff is reserved as unset eFuse sentinel), got {args.rfe}")
    if not args.allow_non_r15 and args.rfe != 50:
        ap.error(f"R15 release contract requires --rfe 50 (got {args.rfe}); pass --allow-non-r15 for lab overrides")

    try:
        vals = load_xml_values(args.input)
        buf = build_efuse_overlay(vals, args.rfe)
        if not args.allow_non_r15:
            validate_efuse(buf)
        write_blob(args.output, buf)
    except (KeyError, OSError, ValueError) as exc:
        ap.error(str(exc))
    print(f"Wrote {args.output} ({len(buf)} bytes, RFE={args.rfe}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
