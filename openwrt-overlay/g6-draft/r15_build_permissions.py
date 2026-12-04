# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Fail closed on masked source checkouts and inaccessible release root paths."""

import os
from pathlib import Path
import stat
import subprocess
import sys

PUBLIC_DIRS = {
    "", "bin", "sbin", "etc", "etc/init.d", "lib", "lib/functions",
    "lib/netifd", "usr", "usr/bin", "usr/lib", "usr/libexec",
    "usr/share", "usr/share/ucode", "usr/share/ucode/wifi",
}
PUBLIC_DATA = {"etc/passwd", "etc/group", "etc/hosts", "etc/services", "etc/protocols"}
PUBLIC_EXEC = {"etc/preinit", "etc/init.d/boot", "etc/init.d/network"}


def require_public_checkout(root):
    paths = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z"]).split(b"\0")
    checked_dirs = {root}
    bad = []
    for name in filter(None, paths):
        path = root / os.fsdecode(name)
        mode = path.lstat().st_mode
        if stat.S_ISREG(mode) and mode & stat.S_IROTH == 0:
            bad.append(f"{path.relative_to(root)}={stat.S_IMODE(mode):04o}")
        for parent in path.parents:
            if parent in checked_dirs:
                break
            checked_dirs.add(parent)
            mode = parent.lstat().st_mode
            if not stat.S_ISDIR(mode) or mode & 0o005 != 0o005:
                bad.append(f"{parent.relative_to(root)}/={stat.S_IMODE(mode):04o}")
    if bad:
        raise ValueError(f"{root} has {len(bad)} masked checkout paths; recreate with umask 022: "
                         + ", ".join(sorted(bad)[:12]))


def require_public_image(listing):
    expected = {p: ("d", "r-x") for p in PUBLIC_DIRS}
    expected.update({p: ("-", "r--") for p in PUBLIC_DATA})
    expected.update({p: ("-", "r-x") for p in PUBLIC_EXEC})
    expected["etc/shadow"] = ("-", "---")
    seen = {}
    for line in listing.splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) != 6:
            continue
        mode, *_, target = fields
        if target == "squashfs-root":
            path = ""
        elif target.startswith("squashfs-root/"):
            path = target[len("squashfs-root/"):].split(" -> ", 1)[0]
        else:
            continue
        if path in expected:
            if path in seen:
                raise ValueError(f"Duplicate SquashFS listing entry: /{path}")
            seen[path] = mode
    failures = []
    for path, (kind, other) in sorted(expected.items()):
        mode = seen.get(path, "missing")
        if len(mode) != 10 or mode[0] != kind or mode[7:] != other or mode[5] == "w":
            failures.append(f"/{path}: {mode}; expected {kind} type, other={other}, no group write")
    if failures:
        raise ValueError("Invalid SquashFS permissions:\n" + "\n".join(failures))


def main():
    action, *args = sys.argv[1:]
    if action == "checkout" and args:
        for root in args:
            require_public_checkout(Path(root).resolve())
    elif action == "squashfs-list" and len(args) == 1:
        require_public_image(Path(args[0]).read_text())
        print("SQUASHFS PERMISSIONS OK: public boot paths accessible, shadow private")
    else:
        raise ValueError("Usage: r15_build_permissions.py checkout ROOT... | squashfs-list LIST")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"ERROR: {exc}")
