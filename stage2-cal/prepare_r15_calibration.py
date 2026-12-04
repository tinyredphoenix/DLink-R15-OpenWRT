#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Stage checked unit calibration and bind its private record to the final image."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from gen_8192fe_cal import build_cal_blob
from gen_8852ae_efuse import build_efuse_overlay
from r15_calibration import MAX_XML_BYTES, parse_xml_values, validate_efuse, validate_r15c, write_blob

BLOB24 = "r15-8192fe-cal.bin"
BLOB5 = "r15-8852ae-efuse.bin"
BLOBS = {BLOB24: 124, BLOB5: 1536}
PRIVATE = "calibration.private.json"
BOARD = "dlink,r15-a1"
DIGEST = re.compile(r"[0-9a-f]{64}")
ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate calibration record key: {key}")
        result[key] = value
    return result


def read_bounded(path: Path, limit: int, *, private: bool = False) -> bytes:
    if not path.is_file():
        raise ValueError(f"Expected a regular calibration input: {path.name}")
    with path.open("rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or (private and stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError(f"Calibration record must be private (mode 0600 or stricter): {path.name}")
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Calibration input exceeds its declared format size: {path.name}")
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_record(path):
    value = json.loads(read_bounded(path, 8192, private=True), object_pairs_hook=unique_keys)
    if not isinstance(value, dict):
        raise ValueError("Calibration record must be a JSON object")
    return value


def prepare(args):
    record = read_record(args.record)
    kind = "xml" if args.xml else "blobs"
    if set(record) != {"board", "unit", "input_kind", "sha256"} or record["board"] != BOARD:
        raise ValueError("Calibration record must describe a dlink,r15-a1 and the documented fields")
    if not isinstance(record["unit"], str) or not ALIAS.fullmatch(record["unit"]):
        raise ValueError("Use a private short unit alias, not a serial number or MAC address")
    if record["input_kind"] != kind:
        raise ValueError("Calibration record input_kind disagrees with the requested input")
    expected = {"config_hs.xml": MAX_XML_BYTES} if kind == "xml" else BLOBS
    hashes = record["sha256"]
    if not isinstance(hashes, dict) or set(hashes) != set(expected) or not all(
            isinstance(d, str) and DIGEST.fullmatch(d) for d in hashes.values()):
        raise ValueError("Calibration input hashes are missing, malformed or unexpected")
    sources = {}
    for name, limit in expected.items():
        path = args.xml if kind == "xml" else args.blobs / name
        data = read_bounded(path, limit)
        if digest(data) != hashes[name]:
            raise ValueError(f"Calibration input SHA-256 does not match the unit record: {name}")
        sources[name] = data
    if kind == "xml":
        values = parse_xml_values(sources["config_hs.xml"])
        blobs = {BLOB24: build_cal_blob(values, 3, 1), BLOB5: build_efuse_overlay(values, 50)}
    else:
        blobs = sources
    validate_r15c(blobs[BLOB24])
    validate_efuse(blobs[BLOB5])

    if args.output.is_symlink() or not args.output.is_dir() or any(args.output.iterdir()):
        raise ValueError("Calibration staging requires an empty private directory")
    if stat.S_IMODE(args.output.stat().st_mode) & 0o077:
        raise ValueError("Calibration staging directory must be private (mode 0700)")
    for name, data in blobs.items():
        write_blob(args.output / name, data)
    record["generated_sha256"] = {name: digest(data) for name, data in blobs.items()}
    write_blob(args.output / PRIVATE, (json.dumps(record, indent=2, sort_keys=True) + "\n").encode())


def seal(args):
    record = read_record(args.staging / PRIVATE)
    expected = record["generated_sha256"]
    for name, size in BLOBS.items():
        if digest(read_bounded(args.staging / name, size)) != expected[name]:
            raise ValueError(f"Prepared calibration SHA-256 changed: {name}")
    image_hash = hashlib.sha256()
    with args.image.open("rb") as image:
        for block in iter(lambda: image.read(1024 * 1024), b""):
            image_hash.update(block)
    record["image_sha256"] = image_hash.hexdigest()
    write_blob(args.output, (json.dumps(record, indent=2, sort_keys=True) + "\n").encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    prep = commands.add_parser("prepare")
    inputs = prep.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--xml", type=Path)
    inputs.add_argument("--blobs", type=Path)
    prep.add_argument("--record", required=True, type=Path)
    prep.add_argument("--output", required=True, type=Path)
    prep.set_defaults(run=prepare)
    finish = commands.add_parser("seal")
    finish.add_argument("--staging", required=True, type=Path)
    finish.add_argument("--image", required=True, type=Path)
    finish.add_argument("--output", required=True, type=Path)
    finish.set_defaults(run=seal)
    args = parser.parse_args()
    try:
        args.run(args)
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
