#!/usr/bin/env python3
"""Synthetic calibration parser and release format regression tests."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib

TOOLS = Path(__file__).resolve().parents[1] / "stage2-cal"
sys.path.insert(0, str(TOOLS))
from r15_calibration import XML_ROOT, validate_efuse, validate_r15c  # noqa: E402


def csv(byte: int) -> str:
    return ",".join([f"{byte:02x}"] * 14)


VALUES = {
    "HW_WLAN1_11N_THER": "034",
    "HW_WLAN1_11N_XCAP": "0x21",
    **{f"HW_WLAN1_TX_POWER_{name}": csv(20)
       for name in ("CCK_A", "CCK_B", "HT40_1S_A", "HT40_1S_B")},
    **{f"HW_WLAN1_TX_POWER_{name}": csv(0)
       for name in ("DIFF_HT40_2S", "DIFF_HT20", "DIFF_OFDM")},
    "HW_5G_BW40_1S_TSSI_A": "ff," + ",".join(["14"] * 13),
    "HW_5G_BW40_1S_TSSI_B": csv(18),
    "HW_XCAP_WLAN0_AX": "0x2c",
    "HW_THERMAL_A_WLAN0": "31",
    "HW_THERMAL_B_WLAN0": "32",
}


def xml(values=VALUES):
    root = ET.Element(XML_ROOT)
    for name, value in values.items():
        ET.SubElement(root, "Value", Name=name, Value=value)
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


def run(band, file, output, *args, error=None):
    tool = {"24": "gen_8192fe_cal.py", "5": "gen_8852ae_efuse.py"}[band]
    cmd = [sys.executable, str(TOOLS / tool), "-i", str(file), "-o", str(output), *args]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if error:
        assert result.returncode != 0 and error in result.stderr, (cmd, result.stderr)
    else:
        assert result.returncode == 0, (cmd, result.stderr)


def reject(fn, blob, expected):
    try:
        fn(blob)
    except ValueError as exc:
        assert expected in str(exc), exc
    else:
        raise AssertionError("invalid calibration blob accepted")


with tempfile.TemporaryDirectory(prefix="r15-cal-fixtures-") as temp:
    root = Path(temp)
    source, out24, out5 = (root / name for name in ("fixture.xml", "cal24", "cal5"))
    source.write_bytes(b"\xef\xbb\xbf" + xml())
    run("24", source, out24)
    run("5", source, out5)
    b24, b5 = out24.read_bytes(), out5.read_bytes()
    validate_r15c(b24)
    assert validate_efuse(b5) == (13, 14)
    assert b24[12:14] == bytes([34, 33])
    assert b5[0x222] == 0xFF
    for f in (out24, out5):
        assert not stat.S_IMODE(os.stat(f).st_mode) & 0o077

    run("5", source, out5, "--rfe", "51", error="R15 release contract requires --rfe 50")
    run("24", source, out24, "--rfe", "4", error="R15 release contract requires --rfe 3")
    assert out24.read_bytes() == b24 and out5.read_bytes() == b5

    controls = [
        (b"<Other/>", "Expected calibration XML root"),
        (b"\xffraw" + xml(), "utf-8"),
        (b"<!DOCTYPE x>" + xml(), "must not include a DTD"),
        (f"<{XML_ROOT}><Value Name='X'/></{XML_ROOT}>".encode(), "missing Value attribute"),
        (f"<{XML_ROOT}><Value Value='1'/></{XML_ROOT}>".encode(), "malformed Name"),
        (f"<{XML_ROOT}><Value Name='X' Value='1'/><Value Name='X' Value='2'/></{XML_ROOT}>".encode(),
         "Duplicate XML calibration key"),
    ]
    for blob, expected in controls:
        source.write_bytes(blob)
        run("5", source, out5, error=expected)
        run("24", source, out24, error=expected)
        assert out24.read_bytes() == b24 and out5.read_bytes() == b5

    source.write_bytes(xml(dict(VALUES, HW_5G_BW40_1S_TSSI_A=csv(255))))
    run("5", source, out5, error="each RF path")
    source.write_bytes(xml(dict(VALUES, HW_5G_BW40_1S_TSSI_B=csv(18) + ",")))
    run("5", source, out5, error="nonempty hexadecimal byte")
    source.write_bytes(xml(dict(VALUES, HW_WLAN1_TX_POWER_CCK_A="," + csv(20))))
    run("24", source, out24, error="nonempty hexadecimal byte")
    source.write_bytes(xml(dict(VALUES, HW_WLAN1_TX_POWER_HT40_1S_A=csv(64))))
    run("24", source, out24, error="exceeds max 0x3f")
    assert out24.read_bytes() == b24 and out5.read_bytes() == b5
    assert not list(root.glob(".r15-cal-*"))

    corrupt = bytearray(b24)
    corrupt[-1] ^= 1
    reject(validate_r15c, corrupt, "CRC32 mismatch")
    reserved = bytearray(b24)
    reserved[118] = 1
    reserved[-4:] = zlib.crc32(reserved[:-4]).to_bytes(4, "little")
    reject(validate_r15c, reserved, "reserved bytes")
    corrupt = bytearray(b5)
    corrupt[0x400] = 0
    reject(validate_efuse, corrupt, "outside the R15 calibration overlay")

    source.write_bytes(xml())
    record = root / "input-record.json"
    record.write_text(json.dumps({
        "board": "dlink,r15-a1", "unit": "test-unit", "input_kind": "xml",
        "sha256": {"config_hs.xml": hashlib.sha256(source.read_bytes()).hexdigest()},
    }))
    stage = root / "prepare"
    stage.mkdir(mode=0o700)
    prepare = [sys.executable, str(TOOLS / "prepare_r15_calibration.py"), "prepare",
               "--record", str(record), "--xml", str(source), "--output", str(stage)]

    record.chmod(0o644)
    forbidden = subprocess.run(prepare, capture_output=True, text=True)
    assert forbidden.returncode and "must be private" in forbidden.stderr
    record.chmod(0o600)
    source.write_bytes(xml() + b"\n")
    wrong_unit = subprocess.run(prepare, capture_output=True, text=True)
    assert wrong_unit.returncode and "does not match the unit record" in wrong_unit.stderr
    assert not list(stage.iterdir())
    source.write_bytes(xml())
    subprocess.run(prepare, check=True)
    assert (stage / "r15-8192fe-cal.bin").read_bytes() == b24
    assert (stage / "r15-8852ae-efuse.bin").read_bytes() == b5
    # Run the real release staging stanza under the builder's public-output
    # umask. Neither the XML nor prepared-blob branch may create a 0755 stage.
    builder = TOOLS.parent / "openwrt-overlay/g6-draft/build-release.sh"
    stanza = builder.read_text().split("\ntmp_cal=\n", 1)[1].split('\necho "=== 1.', 1)[0]
    blob_record = root / "blob-input-record.json"
    blob_record.write_text(json.dumps({
        "board": "dlink,r15-a1", "unit": "test-unit", "input_kind": "blobs",
        "sha256": {
            "r15-8192fe-cal.bin": hashlib.sha256(b24).hexdigest(),
            "r15-8852ae-efuse.bin": hashlib.sha256(b5).hexdigest(),
        },
    }))
    blob_record.chmod(0o600)
    preamble = (
        'umask 022\nALLOW_UNCAL=0\ntmp_work="$1"\nrepo_root="$2"\n'
        'CAL_RECORD="$3"\nCONFIG_XML="$4"\nCAL_DIR="$5"\n'
    )
    for kind, rec, xml_in, blob_dir in (
        ("xml", record, str(source), ""), ("blobs", blob_record, "", str(stage))
    ):
        parent = root / f"release-stage-{kind}"
        parent.mkdir(mode=0o700)
        subprocess.run(
            ["sh", "-ec", preamble + stanza, "release-cal-fixture", str(parent),
             str(TOOLS.parent), str(rec), xml_in, blob_dir], check=True,
        )
        private_stage = parent / "calibration"
        assert stat.S_IMODE(private_stage.stat().st_mode) == 0o700
        assert (private_stage / "r15-8192fe-cal.bin").read_bytes() == b24
        assert (private_stage / "r15-8852ae-efuse.bin").read_bytes() == b5

    fixture_image = root / "fixture-image"
    fixture_image.write_bytes(b"synthetic image identity only")
    private = root / "fixture.calibration.private.json"
    seal = [sys.executable, str(TOOLS / "prepare_r15_calibration.py"), "seal",
            "--staging", str(stage), "--image", str(fixture_image), "--output", str(private)]
    subprocess.run(seal, check=True)
    assert json.loads(private.read_text())["image_sha256"] == hashlib.sha256(fixture_image.read_bytes()).hexdigest()
    assert stat.S_IMODE(private.stat().st_mode) == 0o600
    (stage / "r15-8192fe-cal.bin").write_bytes(bytes(124))
    altered = subprocess.run(seal, capture_output=True, text=True)
    assert altered.returncode and "Prepared calibration SHA-256 changed" in altered.stderr

    fake_openwrt = root / "owrt-preflight"
    (fake_openwrt / "scripts").mkdir(parents=True)
    # Only the missing private record should cause this refusal. The builder
    # now first requires an actual dedicated Git worktree and lock boundary.
    subprocess.run(["git", "init", "-q", str(fake_openwrt)], check=True)
    refused = subprocess.run(["sh", str(builder), "--openwrt-dir", str(fake_openwrt), "--config-xml", str(source)],
                             capture_output=True, text=True)
    assert refused.returncode == 2 and "require a private --calibration-record" in refused.stderr, refused
    assert not (fake_openwrt / ".r15-build.lock").exists()
    refused = subprocess.run(
        ["sh", str(builder), "--openwrt-dir", str(fake_openwrt), "--allow-uncalibrated",
         "--extra-files", str(root)], capture_output=True, text=True,
    )
    assert refused.returncode == 2 and "cannot take calibration or site inputs" in refused.stderr, refused
    assert not (fake_openwrt / ".r15-build.lock").exists()

print("R15 calibration fixtures passed: both generators, atomic output release validation, and private unit records.")
