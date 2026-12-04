#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""
Generate RTL8192FE RFE-3 user calibration firmware binary from a unit's config_hs.xml.

Reads ONLY the user's own config_hs.xml locally and writes a 124-byte
CRC32-protected binary (default: r15-8192fe-cal.bin) for loading via
request_firmware("rtlwifi/r15-8192fe-cal.bin") or NVMEM.

NEVER commit the generated .bin or config_hs.xml to git.
"""

import argparse
import pathlib
import struct
import sys
import zlib

from r15_calibration import load_xml_values, parse_hex_csv, parse_scalar, validate_r15c, write_blob

MAGIC = b"R15C"
VERSION = 1
TOTAL_LEN = 124
DEFAULT_RFE_TYPE = 3


def build_cal_blob(vals: dict[str, str], rfe_type: int, tx2path: int) -> bytes:
    ther = parse_scalar(vals, "HW_WLAN1_11N_THER")
    xcap = parse_scalar(vals, "HW_WLAN1_11N_XCAP")
    kfree_en = parse_scalar(vals, "HW_WLAN1_11N_KFREE_ENABLE", 0)
    pa_type = parse_scalar(vals, "HW_WLAN1_11N_PA_TYPE", 0)
    tssi_en = parse_scalar(vals, "HW_WLAN1_11N_TSSI_ENABLE", 0)

    if not (0 <= rfe_type <= 0xFFFF):
        raise ValueError(f"rfe_type={rfe_type} out of 16-bit range")
    for label, v in (("KFREE_ENABLE", kfree_en), ("PA_TYPE", pa_type), ("TSSI_ENABLE", tssi_en)):
        if not (0 <= v <= 0xFF):
            raise ValueError(f"HW_WLAN1_11N_{label}={v} out of byte range [0..255]")
    if not (7 <= ther <= 50):
        raise ValueError(f"HW_WLAN1_11N_THER={ther} out of valid RTL8192F range [7..50]")
    if not (1 <= xcap <= 62):
        raise ValueError(f"HW_WLAN1_11N_XCAP={xcap} out of valid RTL8192F range [1..62]")

    cck_a = parse_hex_csv(vals, "HW_WLAN1_TX_POWER_CCK_A", 14)
    cck_b = parse_hex_csv(vals, "HW_WLAN1_TX_POWER_CCK_B", 14)
    ht40_a = parse_hex_csv(vals, "HW_WLAN1_TX_POWER_HT40_1S_A", 14)
    ht40_b = parse_hex_csv(vals, "HW_WLAN1_TX_POWER_HT40_1S_B", 14)
    diff_2s = parse_hex_csv(vals, "HW_WLAN1_TX_POWER_DIFF_HT40_2S", 14)
    diff_ht20 = parse_hex_csv(vals, "HW_WLAN1_TX_POWER_DIFF_HT20", 14)
    diff_ofdm = parse_hex_csv(vals, "HW_WLAN1_TX_POWER_DIFF_OFDM", 14)

    for label, arr in (
        ("CCK_A", cck_a),
        ("CCK_B", cck_b),
        ("HT40_1S_A", ht40_a),
        ("HT40_1S_B", ht40_b),
    ):
        for ch, v in enumerate(arr, start=1):
            if v > 0x3F:
                raise ValueError(f"{label}[ch{ch}]=0x{v:02x} exceeds max 0x3f")

    header = struct.pack(
        "<4sHHHHBBBBBBBB",
        MAGIC,
        VERSION,
        rfe_type & 0xFFFF,
        0,
        TOTAL_LEN,
        ther,
        xcap,
        kfree_en & 0xFF,
        pa_type & 0xFF,
        tssi_en & 0xFF,
        1 if tx2path else 0,
        1,  # regd_etsi=1 (India regdomain)
        0,
    )
    payload = header + cck_a + cck_b + ht40_a + ht40_b + diff_2s + diff_ht20 + diff_ofdm + b"\x00\x00"
    assert len(payload) == TOTAL_LEN - 4
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    return payload + struct.pack("<I", crc)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Build 124-byte RTL8192FE RFE3 calibration blob from router config_hs.xml."
    )
    ap.add_argument("-i", "--input", required=True, type=pathlib.Path, help="Path to unit config_hs.xml")
    ap.add_argument(
        "-o",
        "--output",
        default=pathlib.Path("r15-8192fe-cal.bin"),
        type=pathlib.Path,
        help="Output binary path (default: ./r15-8192fe-cal.bin)",
    )
    ap.add_argument("--rfe", type=lambda x: int(x, 0), default=DEFAULT_RFE_TYPE, help="RFE type (default: 3)")
    ap.add_argument("--tx2path", type=int, default=1, choices=(0, 1), help="2-path TX flag (default: 1)")
    ap.add_argument(
        "--allow-non-r15",
        action="store_true",
        help="Allow non-R15 laboratory RFE/tx2path overrides (rejected by release verifier/driver).",
    )
    args = ap.parse_args()
    if not args.allow_non_r15 and (args.rfe != 3 or args.tx2path != 1):
        ap.error("R15 release contract requires --rfe 3 --tx2path 1; pass --allow-non-r15 for lab overrides")

    try:
        vals = load_xml_values(args.input)
        blob = build_cal_blob(vals, args.rfe, args.tx2path)
        if not args.allow_non_r15:
            validate_r15c(blob)
        write_blob(args.output, blob)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    print(f"Wrote {args.output} ({len(blob)} bytes, RFE={args.rfe}, tx2path={args.tx2path}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
