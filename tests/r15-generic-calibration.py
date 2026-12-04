#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Compare the release extractor to the Python reference without exposing factory data."""
import argparse
from pathlib import Path
import os
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "stage2-cal"))
from gen_8192fe_cal import build_cal_blob
from gen_8852ae_efuse import build_efuse_overlay
from r15_calibration import load_xml_values, validate_efuse, validate_r15c, XML_ROOT

SCALARS = {
    "HW_WLAN1_11N_THER": "7", "HW_WLAN1_11N_XCAP": "0x3E",
    "HW_XCAP_WLAN0_AX": "254", "HW_THERMAL_A_WLAN0": "0",
    "HW_THERMAL_B_WLAN0": "0xCF",
}
ARRAYS = (
    "HW_WLAN1_TX_POWER_CCK_A", "HW_WLAN1_TX_POWER_CCK_B",
    "HW_WLAN1_TX_POWER_HT40_1S_A", "HW_WLAN1_TX_POWER_HT40_1S_B",
    "HW_WLAN1_TX_POWER_DIFF_HT40_2S", "HW_WLAN1_TX_POWER_DIFF_HT20",
    "HW_WLAN1_TX_POWER_DIFF_OFDM", "HW_5G_BW40_1S_TSSI_A", "HW_5G_BW40_1S_TSSI_B",
)


def sample(seed):
    r = random.Random(seed)
    values = SCALARS | {
        key: " , ".join(f"0x{r.randrange(64 if i < 4 else 256):02X}" for _ in range(14))
        for i, key in enumerate(ARRAYS)
    }
    if seed % 2:
        values |= {"HW_WLAN1_11N_KFREE_ENABLE": " 0xFF ", "HW_WLAN1_11N_TSSI_ENABLE": "01",
                   "HW_WLAN1_11N_PA_TYPE": "255"}
    root = ET.Element(XML_ROOT)
    child = ET.SubElement(root, "Dir", Name="test")
    for name, value in values.items():
        ET.SubElement(child, "Value", Name=name, Value=value)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def check(binary, fixture, work, expected):
    paths = (work / "cal24", work / "efuse5")
    result = subprocess.run([binary, fixture, *paths], capture_output=True)
    if expected:
        assert result.returncode == 0, "extractor failed on valid XML"
        values = load_xml_values(fixture)
        cal, efuse = (path.read_bytes() for path in paths)
        validate_r15c(cal)
        validate_efuse(efuse)
        assert cal == build_cal_blob(values, 3, 1), "2.4 GHz byte-for-byte mismatch"
        assert efuse == build_efuse_overlay(values, 50), "5 GHz byte-for-byte mismatch"
        for path in paths:
            path.unlink()
    else:
        assert result.returncode != 0 and not any(p.exists() for p in paths), "invalid XML emitted blobs"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-sample", type=Path, help="optional local sample; never pass this on CI")
    args = parser.parse_args()
    if args.private_sample and os.getenv("GITHUB_ACTIONS"):
        parser.error("private input is prohibited in hosted CI")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        binary = work / "r15-calibration"
        fixture = work / "synthetic.xml"
        subprocess.run([os.getenv("CC", "cc"), "-std=c99", "-Wall", "-Wextra", "-Werror", "-Os",
                        BASE / "openwrt-overlay/package/utils/r15-calibration/src/r15-calibration.c",
                        "-lexpat", "-o", binary], check=True)
        for seed in range(32):
            fixture.write_bytes(sample(seed))
            check(binary, fixture, work, True)
        print("PASS: 32 synthetic XML fixtures; all 124 and 1536 bytes match the Python references")
        xml = sample(0).split(b"?>", 1)[1].lstrip()
        bad = (
            xml.replace(XML_ROOT.encode(), b"other"),
            b"<!DOCTYPE Config_Information_File_HS [<!ENTITY bad 'x'>]>" + xml,
            xml.replace(b"0x3E", b"-1"),
            xml.replace(b"0x3E", b"0xFFFFFF"),
            xml.replace(b"0x3E", b""),
            xml.replace(b" </", b"</")[:-15],
            xml.replace(b"HW_WLAN1_11N_XCAP", b"HW_WLAN1_11N_THER"),
            xml.replace(b"HW_WLAN1_11N_XCAP", b"NotRequired"),
            xml.replace(b"<Dir", b"<Dir xmlns='urn:unexpected'"),
            xml.replace(b"0x3E", b"\x00"),
            b" " * (4 * 1024 * 1024) + xml,
        )
        for item in bad:
            fixture.write_bytes(item)
            check(binary, fixture, work, False)
        print(f"PASS: {len(bad)} malformed, unsupported or oversized XML fixtures emitted no files")
        if args.private_sample:
            try:
                check(binary, args.private_sample, work, True)
            except (OSError, ValueError, KeyError, AssertionError):
                raise SystemExit("FAIL: local OEM sample could not be proven to match") from None
            print("PASS: local OEM XML sample; both outputs match byte-for-byte; no factory values emitted")


if __name__ == "__main__":
    main()
