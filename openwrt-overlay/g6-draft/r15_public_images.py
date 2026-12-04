#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Fail-closed offline checks for the actual public image payloads."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import re
import stat
import struct

from r15_fdt import appended_fdt
from r15_image import MAX_KERNEL, decode_kernel, verify_board_factory_macs, verify_r15_bootargs


FLASH = "/soc/spi@1a400/flash@0/partitions/"
PARTITIONS = (
    ("boot", 0, 0x100000, True),
    ("u-boot-env", 0x100000, 0x20000, False),
    ("u-boot-env2", 0x120000, 0x20000, False),
    ("Config0", 0x140000, 0x80000, True),
    ("Config1", 0x1c0000, 0x80000, True),
    ("ubi_device", 0x240000, 0x7b20000, False),
    ("ODM", 0x7d60000, 0x20000, True),
)
PRIVATE_NAMES = {
    "config_hs.xml", "authorized_keys", "authorized_keys2", "id_dsa", "id_ecdsa", "id_ed25519",
    "id_rsa", "r15-8852ae-efuse.bin", "r15-8192fe-cal.bin", "sysupgrade.tgz",
}
PRIVATE_PEM = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----\r?\n[A-Za-z0-9+/]{16,}")
STATIC_MAC = re.compile(rb"(?i)\b(?:[a-f0-9]{2}:){5}[a-f0-9]{2}\b")
MAC_ASSIGN = re.compile(rb"(?im)^\s*(?:(?:option|list)\s+)?(?:macaddr|bssid|hwaddr|etheraddr)\b")
EXTRACTOR = "usr/libexec/r15-calibration"
PROVISION = "usr/libexec/r15-provision-calibration"
CAL_HOOKS = ("lib/preinit/85_r15_calibration", "etc/uci-defaults/04_r15-calibration")
ENV_HOOK = "etc/uci-defaults/30_uboot-envtools"


def fail(reason):
    raise ValueError(reason)


def verify_entry(name, payload):
    base = PurePosixPath(name).name.lower()
    if (base in PRIVATE_NAMES or base.endswith((".private.pem", ".private.json", "_host_key")) or
        base.endswith((".p12", ".pfx")) or (base.startswith("ssh_host_") and not base.endswith(".pub"))):
        fail("private runtime file included: " + name)
    if PRIVATE_PEM.search(payload) or b"openssh-key-v1\0" in payload[:64]:
        fail("private key material found: " + name)
    if base in {"shadow", "passwd"}:
        for line in payload.splitlines():
            fields = line.split(b":")
            if len(fields) > 1 and fields[1] not in {b"", b"x", b"*", b"!", b"!!", b"!*"}:
                fail("non-default account credential found: " + name)
    if name.startswith(("etc/config/", "etc/board.json")):
        if any(MAC_ASSIGN.search(line) and STATIC_MAC.search(line) for line in payload.splitlines()):
            fail("fixed site MAC configuration found: " + name)


def verify_kernel(path, ram):
    data = path.read_bytes()
    if len(data) >= MAX_KERNEL:
        fail("uImage meets or exceeds the 6 MiB ceiling")
    plain, _, _, _ = decode_kernel(data)
    props, dtb_off = appended_fdt(plain)
    if b"dlink,r15-a1" not in props.get(("/", "compatible"), b"").split(b"\0"):
        fail("wrong board in final DTB")
    bootargs = props.get(("/chosen", "bootargs"))
    if ram:
        if bootargs != b"earlycon rdinit=/init oops=panic panic=3\0":
            fail("initramfs /chosen is not bank-independent")
    else:
        verify_r15_bootargs(bootargs)
    verify_board_factory_macs(props)
    for label, offset, length, ro in PARTITIONS:
        node = FLASH + f"partition@{offset:x}"
        if (props.get((node, "label")) != label.encode() + b"\0" or
            props.get((node, "reg")) != struct.pack(">II", offset, length) or
            ((node, "read-only") in props) != ro):
            fail("wrong partition geometry or write protection: " + label)
    for (node, key), value in props.items():
        if key in {"mac-address", "local-mac-address"} and any(value):
            fail("static MAC included in final DTB: " + node)
    print(f"{path.name}: {len(data)} bytes, sha256={hashlib.sha256(data).hexdigest()}")
    print("DTB: exact partition geometry and protection, no fixed MAC, expected bootargs")
    return plain[:dtb_off]


def unpack_newc(data, pos):
    start = pos
    result = {}
    for _ in range(50000):
        if data[pos:pos + 6] != b"070701" or pos + 110 > len(data):
            fail("invalid embedded newc record")
        fields = [int(data[pos + i:pos + i + 8], 16) for i in range(6, 110, 8)]
        mode, size, namesize = fields[1], fields[6], fields[11]
        names = pos + 110
        end = names + namesize
        if not 1 <= namesize <= 4096 or end > len(data) or data[end - 1] != 0:
            fail("invalid embedded newc name")
        name = data[names:end - 1].decode("utf-8").removeprefix("./").lstrip("/")
        pos = start + ((end - start + 3) & ~3)
        end = pos + size
        if end > len(data) or not name or ".." in PurePosixPath(name).parts or name in result:
            fail("invalid embedded newc path or payload")
        if name == "TRAILER!!!":
            if size:
                fail("invalid newc trailer")
            return result
        result[name] = (mode, data[pos:end])
        pos = start + ((end - start + 3) & ~3)
    fail("embedded newc contains too many entries")


def verify_ram(path):
    plain = verify_kernel(path, True)
    candidates = []
    for match in re.finditer(rb"070701[0-9a-fA-F]{104}", plain):
        try:
            entries = unpack_newc(plain, match.start())
        except ValueError:
            continue
        if all(name in entries for name in ("init", "sbin/init", "bin/busybox", ENV_HOOK)):
            candidates.append(entries)
            break
    if not candidates:
        fail("cannot locate the expected uncompressed embedded initramfs")
    entries = candidates[0]
    build_info = entries.get("etc/r15-build-info", (0, b""))[1].splitlines()
    if b"author=tinyredphoenix" not in build_info or not any(
        re.fullmatch(rb"overlay_git=[0-9a-f]{40}", line) for line in build_info
    ):
        fail("missing valid R15 initramfs build identity")
    for name, (_, data) in entries.items():
        verify_entry(name, data)
    for tool in ("fw_printenv", "ubiattach", "ubimkvol", "ubirmvol", "ubiupdatevol"):
        if not any(PurePosixPath(name).name == tool for name in entries):
            fail("missing RAM installer prerequisite: " + tool)
    if EXTRACTOR in entries or "etc/config/wireless" in entries:
        fail("wired RAM image includes the production Wi-Fi profile")
    print(f"Embedded initramfs: scanned {len(entries)} paths; no private input signatures")


def verify_squashfs(root, kernel):
    verify_kernel(kernel, False)
    checked = 0
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            verify_entry(name, str(path.readlink()).encode())
        elif path.is_file():
            verify_entry(name, path.read_bytes())
        else:
            verify_entry(name, b"")
        checked += 1
    for name in (EXTRACTOR, PROVISION, *CAL_HOOKS, ENV_HOOK):
        path = root / name
        if path.is_symlink() or not path.is_file():
            fail("missing production calibration or envtools integration: " + name)
    for name in (EXTRACTOR, PROVISION):
        if not (root / name).stat().st_mode & stat.S_IXUSR:
            fail("calibration program is not executable: " + name)
    if (root / EXTRACTOR).read_bytes()[:4] != b"\x7fELF":
        fail("on-router calibration extractor is not a native executable")
    if b'ubootenv_add_mtd "u-boot-env2" "0x0" "0x20000" "0x20000"' not in (root / ENV_HOOK).read_bytes():
        fail("missing redundant environment layout")
    print(f"unsquashfs: scanned {checked} paths; no private input signatures; extractor and hooks present")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("initramfs").add_argument("kernel", type=Path)
    sq = modes.add_parser("squashfs")
    sq.add_argument("root", type=Path)
    sq.add_argument("kernel", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "initramfs":
            verify_ram(args.kernel)
        else:
            verify_squashfs(args.root, args.kernel)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"PUBLIC IMAGE VERIFICATION FAILED: {exc}\n")


if __name__ == "__main__":
    main()
