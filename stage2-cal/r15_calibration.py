# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Strict host-side R15 calibration input and release blob contracts."""

import os
from pathlib import Path
import re
import struct
import tempfile
import xml.etree.ElementTree as ET
import zlib

XML_ROOT = "Config_Information_File_HS"
MAX_XML_BYTES = 4 * 1024 * 1024
HEX_BYTE = re.compile(r"(?:0[xX])?[0-9a-fA-F]{1,2}")
SCALAR = re.compile(r"(?:[0-9]+|0[xX][0-9a-fA-F]+)")
EFUSE_SIZE = 0x600
TSSI_SPANS = ((0x222, 0x230), (0x24C, 0x25A))
EFUSE_SCALARS = {0x2B9, 0x2CA, 0x2D0, 0x2D1}
R15C_HEADER = struct.Struct("<4sHHHHBBBBBBBB")


def load_xml_values(path: Path) -> dict[str, str]:
    with path.open("rb") as source:
        raw = source.read(MAX_XML_BYTES + 1)
    return parse_xml_values(raw)


def parse_xml_values(raw: bytes) -> dict[str, str]:
    if len(raw) > MAX_XML_BYTES:
        raise ValueError("Calibration XML exceeds the input limit")
    # Require the extracted UTF-8 XML, never search raw flash for a fragment.
    text = raw.decode("utf-8-sig")
    if "\x00" in text or re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise ValueError("Calibration XML must not include a DTD, entities, or NUL bytes")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid extracted calibration XML: {exc}") from exc
    if root.tag != XML_ROOT:
        raise ValueError(f"Expected calibration XML root <{XML_ROOT}>")

    values: dict[str, str] = {}
    for item in root.iter("Value"):
        name = item.attrib.get("Name")
        if not name or name.strip() != name:
            raise ValueError("Calibration Value record has a missing or malformed Name")
        if name in values:
            raise ValueError(f"Duplicate XML calibration key: {name}")
        if "Value" not in item.attrib:
            raise ValueError(f"Calibration key missing Value attribute: {name}")
        values[name] = item.attrib["Value"].strip()
    return values


def parse_hex_csv(values: dict[str, str], key: str, count: int) -> bytes:
    if key not in values:
        raise ValueError(f"Missing XML calibration key: {key}")
    fields = [x.strip() for x in values[key].split(",")]
    if len(fields) != count or not all(HEX_BYTE.fullmatch(x) for x in fields):
        raise ValueError(f"{key}: expected {count} nonempty hexadecimal byte entries")
    return bytes(int(x, 16) for x in fields)


def parse_scalar(values: dict[str, str], key: str, default: int | None = None) -> int:
    if key not in values:
        if default is not None:
            return default
        raise ValueError(f"Missing XML calibration key: {key}")
    field = values[key]
    if not SCALAR.fullmatch(field):
        raise ValueError(f"{key}: expected decimal or 0x-prefixed hexadecimal")
    return int(field, 16 if field.lower().startswith("0x") else 10)


def tssi_coverage(efuse: bytes) -> tuple[int, int]:
    a, b = (sum(value != 0xFF for value in efuse[start:end]) for start, end in TSSI_SPANS)
    return a, b


def validate_efuse(efuse: bytes) -> tuple[int, int]:
    if len(efuse) != EFUSE_SIZE:
        raise ValueError("5 GHz eFuse must be 1536 bytes")
    if efuse[0x2CA] != 50 or any(efuse[offset] == 0xFF for offset in (0x2B9, 0x2D0, 0x2D1)):
        raise ValueError("5 GHz eFuse has wrong RFE or an unset mandatory scalar")
    allowed = EFUSE_SCALARS | {i for start, end in TSSI_SPANS for i in range(start, end)}
    if any(byte != 0xFF and i not in allowed for i, byte in enumerate(efuse)):
        raise ValueError("5 GHz eFuse writes outside the R15 calibration overlay")
    a, b = tssi_coverage(efuse)
    if not (a and b):
        raise ValueError("5 GHz eFuse requires a non-sentinel TSSI entry on each RF path")
    return a, b


def validate_r15c(blob: bytes) -> None:
    if len(blob) != 124:
        raise ValueError("2.4 GHz calibration must be 124 bytes")
    magic, version, rfe, pad, size, ther, xcap, _, _, _, tx2, etsi, reserved = R15C_HEADER.unpack_from(blob)
    if (magic, version, rfe, pad, size, tx2, etsi, reserved) != (b"R15C", 1, 3, 0, 124, 1, 1, 0):
        raise ValueError("2.4 GHz calibration header does not match the R15 contract")
    if blob[118:120] != bytes(2) or not (7 <= ther <= 50 and 1 <= xcap <= 62):
        raise ValueError("2.4 GHz calibration scalars or reserved bytes are invalid")
    if zlib.crc32(blob[:-4]) != int.from_bytes(blob[-4:], "little"):
        raise ValueError("2.4 GHz calibration CRC32 mismatch")
    if any(byte > 0x3F for byte in blob[20:76]):
        raise ValueError("2.4 GHz calibration TX power index exceeds 0x3f")


def write_blob(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".r15-cal-", delete=False) as out:
            tmp = Path(out.name)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
