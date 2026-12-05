#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Prepare an OEM D-Link R15 MH01 download for U-Boot /upg recovery.

Converts an official AES-128-CBC encrypted D-Link R15 firmware `.bin` into the
plaintext HB record stream expected by the U-Boot uIP/0.9 `/upg` recovery page.
Requires the device's own `Key.firmware` backed up from `/tmp/fota/Key.firmware`
while running stock OEM firmware (never shipped in this repository).
"""

import argparse
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HEADER_SIZE = 16
TRAILER_SIZE = 256
MAX_IMAGE_BYTES = 64 * 1024 * 1024
ROM_ID = b"DLK6E7001001"
RECORD_ORDER = ((9, "mydlink"), (4, "kernel"), (8, "rootfs"))


def icksum(data: bytes) -> int:
    """Compute big-endian 16-bit one's-complement carry sum (0xff odd pad)."""
    view = memoryview(data)
    even = len(view) & ~1
    total = sum(v[0] for v in struct.iter_unpack(">H", view[:even]))
    if even != len(view):
        total += (view[-1] << 8) | 0xFF
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total


def parse_split_pair(blob: bytes, label: str) -> tuple[bytes, bytes]:
    """Split an `MH01` two-part container (`file1` + `file2`)."""
    if len(blob) < 16 or blob[:4] != b"MH01":
        raise ValueError(f"{label}: expected MH01 header")
    magic, len1, len2, _ = struct.unpack("<4sIII", blob[:16])
    del magic
    if len1 == 0 or 16 + len1 + len2 > len(blob):
        raise ValueError(f"{label}: invalid MH01 lengths ({len1}, {len2}) for {len(blob)} bytes")
    file1 = blob[16 : 16 + len1]
    file2 = blob[16 + len1 : 16 + len1 + len2]
    return file1, file2


def verify_hb_stream(hb_stream: bytes) -> list[dict]:
    """Verify the three OEM HB records (mydlink, kernel, rootfs)."""
    off = 0
    records = []
    for expected_kind, name in RECORD_ORDER:
        if off + 80 > len(hb_stream):
            raise ValueError(f"Truncated record header for {name}")
        hdr = hb_stream[off : off + 80]
        if hdr[:12] != ROM_ID:
            raise ValueError(f"Unexpected ROM ID in {name} header: {hdr[:12]!r}")
        if hdr[64:66] != b"HB":
            raise ValueError(f"Missing HB marker in {name} header")
        if icksum(hdr) != 0xFFFF:
            raise ValueError(f"Header icksum mismatch for {name}")
        if hdr[70] != expected_kind:
            raise ValueError(f"Unexpected kind {hdr[70]} for {name} (expected {expected_kind})")
        length = int.from_bytes(hdr[44:48], "big")
        start = off + 80
        end = start + length
        if length == 0 or end > len(hb_stream):
            raise ValueError(f"Invalid payload length {length} for {name}")
        stored_sum = int.from_bytes(hdr[14:16], "big")
        if icksum(hb_stream[start:end]) != stored_sum:
            raise ValueError(f"Payload icksum mismatch for {name}")
        records.append({"kind": name, "payload_bytes": length})
        off = end
    if off != len(hb_stream):
        raise ValueError(f"Trailing bytes after HB records: {len(hb_stream) - off}")
    return records


def decrypt_and_unwrap(encrypted_bin: bytes, key_firmware: Path, openssl_bin: str = "openssl") -> tuple[bytes, list[dict]]:
    """Decrypt a D-Link R15 OEM `.bin` and return `/upg`-ready plaintext HB records."""
    if len(encrypted_bin) > MAX_IMAGE_BYTES:
        raise ValueError("Input firmware exceeds 64 MiB safety cap")

    # Outer MH01 wraps (IV_and_FWenc, Sig2)
    iv_and_fwenc, _sig2 = parse_split_pair(encrypted_bin, "outer container")
    # Inner MH01 wraps (IV_hex, FWenc)
    iv_bytes, fw_enc = parse_split_pair(iv_and_fwenc, "inner IV+FWenc container")
    iv_hex = iv_bytes.decode("ascii").strip()
    if len(iv_hex) != 32 or any(c not in "0123456789abcdefABCDEF" for c in iv_hex):
        raise ValueError(f"Unexpected IV format: {iv_hex!r}")
    if not fw_enc.startswith(b"Salted__"):
        raise ValueError("Encrypted payload does not begin with OpenSSL Salted__ header")

    with tempfile.TemporaryDirectory(prefix="r15-oem-dec-") as tmpdir:
        tmp = Path(tmpdir)
        enc_path = tmp / "fwenc.bin"
        dec_path = tmp / "fw_sig1.bin"
        enc_path.write_bytes(fw_enc)
        res = subprocess.run(
            [
                openssl_bin,
                "aes-128-cbc",
                "-d",
                "-md",
                "sha256",
                "-in",
                str(enc_path),
                "-out",
                str(dec_path),
                "-kfile",
                str(key_firmware),
                "-iv",
                iv_hex,
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"OpenSSL decryption failed: {res.stderr.strip()}")
        fw_and_sig1 = dec_path.read_bytes()

    # Decrypted payload wraps (FW_with_MH01_header_and_trailer, Sig1)
    fw_full, _sig1 = parse_split_pair(fw_and_sig1, "decrypted FW+Sig1 container")
    if len(fw_full) <= HEADER_SIZE + TRAILER_SIZE or fw_full[:4] != b"MH01":
        raise ValueError("Decrypted FW container missing expected 16-byte MH01 prefix and trailer")

    hb_stream = fw_full[HEADER_SIZE:-TRAILER_SIZE]
    records = verify_hb_stream(hb_stream)
    return hb_stream, records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encrypted_oem_bin", type=Path, help="Official encrypted D-Link R15 OEM .bin")
    parser.add_argument("key_firmware", type=Path, help="Router-extracted Key.firmware file")
    parser.add_argument("output_recovery_bin", type=Path, help="Output /upg-ready plaintext HB record stream")
    parser.add_argument("--openssl", default="openssl", help="Path to openssl executable")
    args = parser.parse_args()

    if not args.encrypted_oem_bin.is_file():
        print(f"ERROR: missing input image: {args.encrypted_oem_bin}", file=sys.stderr)
        return 1
    if not args.key_firmware.is_file():
        print(f"ERROR: missing Key.firmware: {args.key_firmware}", file=sys.stderr)
        return 1

    try:
        hb_stream, records = decrypt_and_unwrap(
            args.encrypted_oem_bin.read_bytes(), args.key_firmware, openssl_bin=args.openssl
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    args.output_recovery_bin.write_bytes(hb_stream)
    print(f"Wrote {len(hb_stream)} bytes to {args.output_recovery_bin}")
    for rec in records:
        print(f"  verified record: {rec['kind']} ({rec['payload_bytes']} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
