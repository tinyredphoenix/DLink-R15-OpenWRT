#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Record the exact hardware candidate. Does not evaluate tester approval."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

STEM = "openwrt-realtek-rtl960x-dlink_r15-a1"
IMAGE = STEM + "-squashfs-sysupgrade.bin"

directory = Path(os.environ["IMAGE_DIR"])
commit = os.environ["GITHUB_SHA"]
if not re.fullmatch(r"[a-f0-9]{40}", commit):
    raise SystemExit("unexpected CI source SHA")
if subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() != commit:
    raise SystemExit("candidate build checkout differs from the CI source SHA")
image = directory / IMAGE
if sorted(p.name for p in directory.glob("*.bin")) != [IMAGE] or not image.is_file() or image.is_symlink():
    raise SystemExit("candidate must contain the one expected sysupgrade image")
provenance = (directory / (STEM + ".provenance.txt")).read_text().splitlines()
if f"overlay_git={commit}" not in provenance:
    raise SystemExit("candidate image source provenance mismatch")
if "public_mode=squashfs" not in provenance:
    raise SystemExit("candidate image is not a public generic SquashFS build")
subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=directory, check=True)
with image.open("rb") as data:
    digest = hashlib.file_digest(data, "sha256").hexdigest()
entries = (directory / "SHA256SUMS").read_text().splitlines()
if not any(line in {f"{digest}  {IMAGE}", f"{digest}  ./{IMAGE}"} for line in entries):
    raise SystemExit("candidate image digest not present in the build checksum manifest")
record = {
    "schema": 1,
    "status": "candidate-not-a-release",
    "board": "dlink,r15-a1",
    "profile": "squashfs-sysupgrade",
    "repository": os.environ["GITHUB_REPOSITORY"],
    "run_id": int(os.environ["GITHUB_RUN_ID"]),
    "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    "source_commit": commit,
    "image": {"name": IMAGE, "sha256": digest, "bytes": image.stat().st_size},
}
with (directory / "CANDIDATE.json").open("x") as out:
    json.dump(record, out, indent=2)
    out.write("\n")
