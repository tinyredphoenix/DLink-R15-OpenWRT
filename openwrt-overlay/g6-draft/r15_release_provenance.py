#!/usr/bin/env python3
"""Generate deterministic R15 source/build inventory; private input bytes stay out."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files_index(root, paths):
    result = []
    for rel in sorted(set(paths)):
        path = root / rel
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            result.append({"path": rel, "link_target_sha256":
                           hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()})
        elif stat.S_ISREG(mode):
            result.append({"path": rel, "size": path.stat().st_size,
                           "executable": bool(mode & stat.S_IXUSR), "sha256": digest(path)})
        else:
            raise ValueError(f"not a regular project input: {rel}")
    return result


def git_index(root, allow_dirty=False):
    root = root.resolve()
    if Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip())).resolve() != root:
        raise ValueError("run from the root of the exact Git checkout, not an archive or parent Git tree")
    dirty = bool(git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all"))
    if dirty and not allow_dirty:
        raise ValueError("source checkout is dirty; use an exact clean Git revision")
    listed = git(root, "ls-files", "-c", "-z").split(b"\0")[:-1]
    return {
        "git_commit": git(root, "rev-parse", "HEAD").decode().strip(),
        "git_tree": git(root, "rev-parse", "HEAD^{tree}").decode().strip(),
        "dirty": dirty,
        "files": files_index(root, [os.fsdecode(x) for x in listed]),
    }


def private_summary(root):
    if not root.is_dir():
        return {"count": 0, "inventory_sha256": None}
    names = [p.relative_to(root).as_posix() for p in root.rglob("*")
             if p.is_symlink() or not p.is_dir()]
    index = files_index(root, names)
    # The summary does not expose any path, credential or calibration bytes.
    inventory = json.dumps(index, sort_keys=True, separators=(",", ":")).encode()
    return {"count": len(index), "inventory_sha256": hashlib.sha256(inventory).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--private", action="store_true")
    args = parser.parse_args()
    try:
        root = args.root.resolve()
        result = private_summary(root) if args.private else git_index(root, args.allow_dirty)
        print(json.dumps(result, sort_keys=True, indent=2))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
