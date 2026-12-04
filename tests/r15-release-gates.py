#!/usr/bin/env python3
"""Synthetic negatives for the strict release inventory and provenance helpers."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft"))
import r15_release_artifacts as artifacts
from r15_release_provenance import git_index, private_summary


class ReleaseGates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="r15-release-gates-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def packages(self):
        packages = sorted(artifacts.PACKAGES)
        db = self.write("lib/apk/db/installed", "".join(
            f"P:{name}\nV:1\nA:mips_24kc\n\n" for name in packages).encode())
        manifest = self.write("manifest", "".join(f"{name} - 1\n" for name in packages).encode())
        return db, manifest

    def test_manifest_checks_versions_and_full_installed_set(self):
        db, manifest = self.packages()
        artifacts.verify_packages(self.root, manifest)
        manifest.write_text(manifest.read_text().replace("kernel - 1", "kernel - 2"))
        with self.assertRaisesRegex(ValueError, "differs.*kernel"):
            artifacts.verify_packages(self.root, manifest)
        manifest.write_text(manifest.read_text().replace("kernel - 2", "kernel - 1"))
        db.write_text(db.read_text() + "P:surprise\nV:1\nA:noarch\n\n")
        with self.assertRaisesRegex(ValueError, "differs.*surprise"):
            artifacts.verify_packages(self.root, manifest)

    def test_rejects_wrong_package_arch(self):
        db, manifest = self.packages()
        db.write_text(db.read_text().replace("mips_24kc", "aarch64", 1))
        with self.assertRaisesRegex(ValueError, "architecture"):
            artifacts.verify_packages(self.root, manifest)

    def test_required_runtime_package_check_catches_pppoe(self):
        db, _ = self.packages()
        db.write_text(db.read_text().replace("P:ppp-mod-pppoe\nV:1\nA:mips_24kc\n\n", ""))
        with self.assertRaisesRegex(ValueError, "ppp-mod-pppoe"):
            artifacts.verify_packages(self.root, None)

    def test_reject_same_length_firmware_replacement(self):
        old = artifacts.FIRMWARE
        self.addCleanup(setattr, artifacts, "FIRMWARE", old)
        artifacts.FIRMWARE = {"test": hashlib.sha256(b"original").hexdigest()}
        p = self.write("lib/firmware/test", b"original")
        artifacts.verify_firmware(self.root, False, False)
        p.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            artifacts.verify_firmware(self.root, False, False)

    def test_excluded_firmware_inventory_and_symlink(self):
        old = artifacts.FIRMWARE
        self.addCleanup(setattr, artifacts, "FIRMWARE", old)
        artifacts.FIRMWARE = {"test": hashlib.sha256(b"original").hexdigest()}
        p = self.write("lib/firmware/test", b"original")
        other = self.write("lib/firmware/lab-extra", b"x")
        with self.assertRaisesRegex(ValueError, "inventory mismatch"):
            artifacts.verify_firmware(self.root, False, False)
        other.unlink()
        p.unlink()
        p.symlink_to("/never/read/abs/path")
        with self.assertRaisesRegex(ValueError, "regular file"):
            artifacts.verify_firmware(self.root, False, False)

    def test_mips_sstrip_userland_program_headers(self):
        magic = b"\x7fELF\x01\x02\x01" + bytes(9)
        fields = (2, 8, 1, 0, 52, 0, 0x70001000, 52, 32, 1, 0, 0, 0)
        ph = (1, 84, 0, 0, 4, 4, 5, 4)
        f = self.write("bin", magic + struct.pack(">HHIIIIIHHHHHH", *fields)
                       + struct.pack(">8I", *ph) + b"test")
        self.assertIsNone(artifacts.Elf(f, {2, 3}).interp)
        data = f.read_bytes()
        f.write_bytes(data[:-2])
        with self.assertRaisesRegex(ValueError, "segment outside"):
            artifacts.Elf(f, {2, 3})

    def test_source_inventory_binds_tree_and_tracked_bytes(self):
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        file = self.write("file", b"one")
        subprocess.run(["git", "-C", str(self.root), "add", "file"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"], check=True)
        result = git_index(self.root)
        self.assertRegex(result["git_commit"], "^[0-9a-f]{40}$")
        self.assertRegex(result["git_tree"], "^[0-9a-f]{40}$")
        self.assertEqual(result["files"][0]["sha256"], hashlib.sha256(b"one").hexdigest())
        file.write_text("two")
        with self.assertRaisesRegex(ValueError, "dirty"):
            git_index(self.root)
        new = git_index(self.root, allow_dirty=True)
        self.assertTrue(new["dirty"])
        self.assertNotEqual(new["files"], result["files"])

    def test_summary_does_not_emit_private_names_or_values(self):
        self.write("device-private-name", b"synthetic content")
        summary = private_summary(self.root)
        self.assertEqual(set(summary), {"count", "inventory_sha256"})
        self.assertEqual(summary["count"], 1)
        self.assertNotIn("device-private-name", repr(summary))
        self.assertNotIn("synthetic content", repr(summary))


if __name__ == "__main__":
    unittest.main(verbosity=2)
