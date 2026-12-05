#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Synthetic round-trip tests for tools/prepare-oem-recovery.py."""

import importlib.util
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

TOOLS_PATH = Path(__file__).resolve().parents[1] / "tools" / "prepare-oem-recovery.py"
SPEC = importlib.util.spec_from_file_location("prepare_oem_recovery", str(TOOLS_PATH))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def make_hb_record(kind: int, payload: bytes) -> bytes:
    hdr = bytearray(80)
    hdr[0:12] = MOD.ROM_ID
    hdr[14:16] = MOD.icksum(payload).to_bytes(2, "big")
    hdr[44:48] = len(payload).to_bytes(4, "big")
    hdr[64:66] = b"HB"
    hdr[70] = kind
    comp = (~MOD.icksum(bytes(hdr))) & 0xFFFF
    hdr[12:14] = comp.to_bytes(2, "big")
    return bytes(hdr) + payload


class OemRecoveryTest(unittest.TestCase):
    def test_roundtrip_encrypted_mh01_unwrap_and_verify(self):
        hb = (
            make_hb_record(9, b"mydlink-fixture")
            + make_hb_record(4, b"kernel-fixture-123")
            + make_hb_record(8, b"rootfs-fixture-xyz")
        )
        fw_full = struct.pack("<4sIII", b"MH01", len(hb), 0, 0) + hb + (b"\x5A" * 256)
        fw_sig1 = struct.pack("<4sIII", b"MH01", len(fw_full), 256, 0) + fw_full + (b"S1" * 128)

        with tempfile.TemporaryDirectory(prefix="r15-oem-test-") as td:
            tdp = Path(td)
            key_file = tdp / "Key.firmware"
            key_file.write_bytes(b"synthetic-test-key-not-real")
            iv_hex = "0123456789abcdef0123456789abcdef"
            raw_in = tdp / "raw.bin"
            enc_out = tdp / "enc.bin"
            raw_in.write_bytes(fw_sig1)
            subprocess.run(
                [
                    "openssl",
                    "aes-128-cbc",
                    "-e",
                    "-md",
                    "sha256",
                    "-in",
                    str(raw_in),
                    "-out",
                    str(enc_out),
                    "-kfile",
                    str(key_file),
                    "-iv",
                    iv_hex,
                ],
                check=True,
                capture_output=True,
            )
            fw_enc = enc_out.read_bytes()
            iv_blob = (iv_hex + "\n").encode("ascii")
            iv_fwenc = struct.pack("<4sIII", b"MH01", len(iv_blob), len(fw_enc), 0) + iv_blob + fw_enc
            outer = struct.pack("<4sIII", b"MH01", len(iv_fwenc), 256, 0) + iv_fwenc + (b"S2" * 128)

            out_hb, recs = MOD.decrypt_and_unwrap(outer, key_file)
            self.assertEqual(out_hb, hb)
            self.assertEqual([r["kind"] for r in recs], ["mydlink", "kernel", "rootfs"])

    def test_rejects_bad_checksum_in_hb_stream(self):
        hb = bytearray(
            make_hb_record(9, b"aaa") + make_hb_record(4, b"bbb") + make_hb_record(8, b"ccc")
        )
        hb[-1] ^= 0xFF
        with self.assertRaisesRegex(ValueError, "Payload icksum mismatch"):
            MOD.verify_hb_stream(bytes(hb))


if __name__ == "__main__":
    unittest.main()
