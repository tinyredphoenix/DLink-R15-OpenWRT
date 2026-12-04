#!/usr/bin/env python3
"""Synthetic strict firmware metadata, archive and LZMA envelope tests."""
import io
import json
import lzma
from pathlib import Path
import struct
import sys
import tarfile
import tempfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft"))
from r15_image import BASE, decode_kernel, extract_sysupgrade

BOARD = {"supported_devices": ["dlink,r15-a1"],
         "version": {"board": "dlink_r15-a1", "target": "realtek/rtl960x"}}


def packed(members):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for path, content in members:
            info = tarfile.TarInfo(path)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return data.getvalue()


def trailer(data, meta=BOARD, kind=1):
    body = bytes(8) + json.dumps(meta).encode()
    crc = zlib.crc32(data + body) ^ 0xFFFFFFFF
    return data + body + struct.pack(">4sIB3sI", b"FWx0", crc, kind, bytes(3), len(body) + 16)


def kernel(payload, load=0x80100000):
    prefix = struct.pack(">7I4B", 0x27051956, 0, 0, len(payload), load, load,
                         zlib.crc32(payload), 5, 5, 2, 3) + bytes(32)
    return prefix[:4] + struct.pack(">I", zlib.crc32(prefix)) + prefix[8:] + payload


def reject(fn, message):
    try:
        fn()
    except ValueError as exc:
        assert message in str(exc), exc
    else:
        raise AssertionError(f"Missing rejection: {message}")


plain = b"Linux version 6.18.64 (r15 fixture)\x00"
lz = lzma.compress(plain, format=lzma.FORMAT_ALONE)
k = kernel(lz)
assert decode_kernel(k)[0] == plain
reject(lambda: decode_kernel(kernel(lz, load=0x80200000)), "load or entry")
reject(lambda: decode_kernel(kernel(lz + b"junk")), "trailing data")
reject(lambda: decode_kernel(kernel(lz[:-3])), "truncated")
members = [(f"{BASE}/CONTROL", b"BOARD=dlink_r15-a1\n"), (f"{BASE}/kernel", k),
           (f"{BASE}/root", b"hsqs" + bytes(96))]
tar = packed(members)
valid = trailer(tar)
with tempfile.TemporaryDirectory(prefix="r15-image-fixtures-") as tmp:
    directory = Path(tmp)
    path = directory / "image"
    path.write_bytes(valid)
    extract_sysupgrade(path, directory)
    assert (directory / BASE / "kernel").read_bytes() == k
    bad_crc = bytearray(valid)
    bad_crc[0] ^= 1
    cases = [
        (tar, "fwtool"),
        (bad_crc, "CRC mismatch"),
        (trailer(tar, kind=0), "unsigned"),
        (trailer(tar, meta={"supported_devices": ["second,product"]}), "wrong supported device"),
        (trailer(packed(members + [members[1]])), "Duplicate sysupgrade"),
        (trailer(tar + b"X" + bytes(511)), "nonzero data after"),
    ]
    for blob, expected in cases:
        path.write_bytes(blob)
        reject(lambda: extract_sysupgrade(path, directory), expected)

print("R15 image-envelope fixtures passed (fwtool CRC, exact tar members, uImage address, and LZMA EOF).")
