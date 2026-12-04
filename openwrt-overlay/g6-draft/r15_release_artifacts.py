#!/usr/bin/env python3
"""R15 release content checks for a locally extracted SquashFS image."""
import argparse
import hashlib
from pathlib import Path
import re
import stat
import struct

FIRMWARE = {
    "regulatory.db": "c682b8e0f2f61385929586409f092638ba84dd795503d220be15b5c3d16dd75d",
    "rtlwifi/rtl8192fufw.bin": "3001f8b50176ede76d0cde20c7c7ff84ebe12331049e65e1a1a768b1d45b74de",
    "rtw89/rtw8852a_fw.bin": "7eb1fe457f5a704b7a4f05a66c67cfa6af2f1142566b640c8e402445d04b0159",
}
CALIBRATION = {"rtlwifi/r15-8192fe-cal.bin", "rtw89/r15-8852ae-efuse.bin"}
PACKAGES = set("""
kernel kmod-rtl8192fe rtl8192fu-firmware kmod-r15-efuse-nvmem kmod-rtw89-8852ae
wpad-mbedtls luci sqm-scripts usteer iperf3 flock iw jsonfilter ubus uci wireguard-tools
firewall4 uboot-envtools ethtool netifd odhcp6c odhcpd-ipv6only ppp ppp-mod-pppoe dnsmasq
""".split())
EXECUTABLES = (
    "usr/sbin/iw", "usr/bin/util-linux-flock", "usr/bin/iperf3", "usr/bin/wg",
    "sbin/netifd", "usr/sbin/pppd", "usr/sbin/odhcp6c", "usr/sbin/wpad", "sbin/usteerd",
)
PROTOCOLS = ("lib/netifd/proto/dhcp.sh", "lib/netifd/proto/dhcpv6.sh",
             "lib/netifd/proto/ppp.sh")


def must(condition, reason):
    if not condition:
        raise ValueError(reason)


def regular(path, executable=False):
    meta = path.lstat()
    must(stat.S_ISREG(meta.st_mode) and meta.st_size > 0, f"{path}: expected nonempty regular file")
    must(not meta.st_mode & 0o6022, f"{path}: unexpectedly writable or privileged mode")
    if executable:
        must(bool(meta.st_mode & 0o111), f"{path}: missing executable mode")
    return path


def file_set(path):
    result = set()
    for entry in sorted(path.rglob("*")):
        if entry.is_symlink() or not entry.is_dir():
            result.add(entry.relative_to(path).as_posix())
    return result


def read_cstr(data, offset):
    must(offset < len(data), "ELF string offset out of range")
    end = data.find(b"\0", offset)
    must(end >= 0, "unterminated ELF string")
    return data[offset:end].decode("ascii")


class Elf:
    def __init__(self, path, types):
        data = regular(path).read_bytes()
        self.label = path.name
        must(len(data) >= 52 and data[:7] == b"\x7fELF\x01\x02\x01",
             f"{path.name}: expected ELF32 MSB")
        fields = struct.unpack_from(">HHIIIIIHHHHHH", data, 16)
        (kind, machine, version, _, phoff, shoff, flags, ehsize, phsize, phcount,
         shsize, shcount, shstr) = fields
        must(kind in types and machine == 8 and version == 1 and ehsize == 52,
             f"{path.name}: wrong ELF type/machine/version")
        must(flags & 0xF0000000 == 0x70000000, f"{path.name}: expected MIPS32r2 architecture")
        self.interp = None
        if kind != 1:
            must(phoff >= 52 and phsize == 32 and phcount > 0 and
                 phoff + phsize * phcount <= len(data), f"{path.name}: invalid program headers")
            executable_segment = False
            for offset in range(phoff, phoff + phsize * phcount, phsize):
                tag, pos, _, _, size, memsize, pf, _ = struct.unpack_from(">8I", data, offset)
                must(pos + size <= len(data), f"{path.name}: program segment outside file")
                if tag == 1:
                    must(size <= memsize, f"{path.name}: PT_LOAD filesz exceeds memsz")
                    executable_segment |= bool(pf & 1 and size)
                if tag == 3:
                    must(not self.interp and size > 1, f"{path.name}: invalid PT_INTERP")
                    raw = data[pos:pos + size]
                    must(raw.endswith(b"\0") and b"\0" not in raw[:-1],
                         f"{path.name}: invalid interpreter string")
                    self.interp = raw[:-1].decode("ascii")
            must(executable_segment, f"{path.name}: no executable load segment")
            # Target binaries are usually sstrip'ed and have no section
            # table. Modules below always have one, including .symtab.
            return
        must(shoff >= 52 and shsize == 40 and shcount > 0 and 0 < shstr < shcount and
             shoff + shsize * shcount <= len(data), f"{path.name}: malformed section table")
        self.headers = [struct.unpack_from(">10I", data, shoff + i * shsize) for i in range(shcount)]
        self.data = data
        self.sections = {}
        strings = self.payload(shstr, 3)
        for idx, header in enumerate(self.headers):
            name = read_cstr(strings, header[0])
            if name:
                # Multiple .text/.data section names are not relevant to
                # the metadata lanes; verify uniqueness for the ones we use.
                self.sections.setdefault(name, []).append(idx)
            if header[1] != 8:  # SHT_NOBITS has no file payload
                self.payload(idx)

    def payload(self, idx, expected=None):
        must(0 <= idx < len(self.headers), f"{self.label}: invalid section index")
        _, typ, _, _, pos, size, _, _, _, _ = self.headers[idx]
        must((expected is None or typ == expected) and pos + size <= len(self.data),
             f"{self.label}: invalid section bounds or type")
        return self.data[pos:pos + size]

    def get(self, name, kind=None):
        indices = self.sections.get(name, [])
        must(len(indices) <= 1, f"{self.label}: duplicate {name}")
        if not indices:
            return b""
        return self.payload(indices[0], kind)

    def symbols(self):
        must(len(self.sections.get(".symtab", [])) == 1, f"{self.label}: missing symbol table")
        idx = self.sections[".symtab"][0]
        header = self.headers[idx]
        strings = self.payload(header[6], 3)
        payload = self.payload(idx, 2)
        must(header[9] == 16 and len(payload) % 16 == 0, f"{self.label}: malformed symbol table")
        defined, undefined = set(), set()
        for name, _, _, info, _, shidx in struct.iter_unpack(">IIIBBH", payload):
            if not name:
                continue
            label = read_cstr(strings, name)
            binding = info >> 4
            if not shidx and binding == 1:
                undefined.add(label)
            elif shidx:
                defined.add(label)
        kstrings = {
            x.decode("ascii") for x in self.get("__ksymtab_strings", 1).split(b"\0") if x
        }
        exports = defined & kstrings
        undefined.discard("_GLOBAL_OFFSET_TABLE_")
        return exports, undefined

    def modinfo(self, release):
        raw = self.get(".modinfo", 1)
        must(raw and self.get(".gnu.linkonce.this_module", 1) and
             any(self.get(n, 1) for n in (".text", ".init.text", ".exit.text")),
             f"{self.label}: incomplete kernel module")
        tags = {}
        for line in raw.decode("utf-8").split("\0"):
            if "=" in line:
                tag, value = line.split("=", 1)
                tags.setdefault(tag, []).append(value)
        version = tags.get("vermagic", [])
        must(len(version) == 1 and version[0].partition(" ")[0] == release and
             any(tags.get("license", [])), f"{self.label}: mismatched vermagic/license")
        depends = tags.get("depends", [""])
        must(len(depends) == 1, f"{self.label}: duplicate depends metadata")
        return version[0], set(filter(None, depends[0].split(",")))


def parse_manifest(path):
    result = {}
    for line in regular(path).read_text().splitlines():
        name, separator, version = line.partition(" - ")
        must(separator and re.fullmatch(r"[a-zA-Z0-9_.+-]+", name) and version and name not in result,
             "invalid or duplicate package row in manifest")
        result[name] = version
    return result


def parse_apk(path):
    result = {}
    for block in regular(path).read_text().strip().split("\n\n"):
        fields = {}
        for line in block.splitlines():
            if line[:2] in ("P:", "V:", "A:"):
                must(line[0] not in fields, "duplicate APK package field")
                fields[line[0]] = line[2:]
        name = fields.get("P")
        must(name and name not in result and fields.get("V") and fields.get("A") in ("mips_24kc", "noarch"),
             f"invalid APK package identity/version/architecture: {name}")
        result[name] = fields["V"]
    return result


def verify_packages(root, manifest):
    bundle = parse_apk(root / "lib/apk/db/installed")
    missing = PACKAGES - bundle.keys()
    must(not missing, f"missing runtime packages: {', '.join(sorted(missing))}")
    if manifest:
        ref = parse_manifest(manifest)
        diff = {name for name in ref.keys() | bundle.keys() if ref.get(name) != bundle.get(name)}
        must(not diff, f"manifest differs from installed APK inventory: {', '.join(sorted(diff))}")
        print(f"PACKAGE INVENTORY OK: {len(bundle)} exact package and version matches")
    else:
        print(f"PACKAGE INVENTORY: {len(bundle)} installed APK records; no external manifest supplied")


def builtin_exports(symvers, kernel_config):
    cfg = regular(kernel_config).read_text()
    must("CONFIG_MODULES=y" in cfg.splitlines() and "# CONFIG_MODVERSIONS is not set" in cfg.splitlines(),
         "unsupported kernel module ABI (this checker does not validate CRC modversions)")
    exports = set()
    for line in regular(symvers).read_text().splitlines():
        fields = line.split("\t")
        must(len(fields) >= 4 and re.fullmatch(r"0x[0-9a-fA-F]{8}", fields[0]), "malformed Module.symvers row")
        if fields[2] == "vmlinux":
            exports.add(fields[1])
    must(len(exports) > 100, "incomplete vmlinux export table")
    return exports


def verify_modules(root, release, allowlist, allow_extra, symvers, kernel_config):
    modules_root = root / "lib/modules"
    must(sorted(p.name for p in modules_root.iterdir()) == [release], "unexpected module release directory")
    base = modules_root / release
    names = file_set(base)
    must(not any(".ko." in x or (x.endswith(".ko") and "/" in x) for x in names),
         "compressed or nested modules are outside the R15 release lane")
    paths = {name for name in names if name.endswith(".ko")}
    expected = set(regular(allowlist).read_text().splitlines())
    must(expected and expected <= paths, f"missing release modules: {', '.join(sorted(expected - paths))}")
    must(allow_extra or paths == expected, f"unexpected module artifacts: {', '.join(sorted(paths - expected))}")
    module_names = {Path(p).stem.replace("-", "_") for p in paths}
    versions, exports, imports = set(), set(), {}
    for name in sorted(paths):
        elf = Elf(base / name, {1})
        version, needs = elf.modinfo(release)
        versions.add(version)
        absent = {value.replace("-", "_") for value in needs} - module_names
        must(not absent, f"{name}: missing modinfo dependency: {', '.join(sorted(absent))}")
        if symvers:
            owned, imports[name] = elf.symbols()
            exports |= owned
    must(len(versions) == 1, "kernel modules do not share one vermagic")
    if symvers:
        exports |= builtin_exports(symvers, kernel_config)
        for name, required in imports.items():
            unknown = required - exports
            must(not unknown, f"{name}: unresolved strong kernel symbols: {', '.join(sorted(unknown))}")
        print(f"MODULE ABI OK: {len(paths)} modules, strong imports resolved with build Module.symvers")
    else:
        print(f"MODULE STRUCTURE OK: {len(paths)} modules; no build Module.symvers linkage check")


def verify_firmware(root, calibrated, allow_extra):
    base = root / "lib/firmware"
    found = file_set(base)
    expected = FIRMWARE.keys() | (CALIBRATION if calibrated else set())
    must(allow_extra or found == expected,
         f"firmware inventory mismatch (missing={sorted(expected - found)}, extra={sorted(found - expected)})")
    for name, expected_sha in FIRMWARE.items():
        with regular(base / name).open("rb") as stream:
            got = hashlib.file_digest(stream, "sha256").hexdigest()
        must(got == expected_sha, f"firmware SHA-256 mismatch: {name}")
    for name in CALIBRATION:
        path = base / name
        if calibrated:
            regular(path)
        else:
            must(not path.exists() and not path.is_symlink(), "compile-only image contains unit calibration")
    print("FIRMWARE OK: pinned WLAN and regulatory payload SHA-256 verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("release")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--symvers", type=Path)
    parser.add_argument("--kernel-config", type=Path)
    parser.add_argument("--calibrated", action="store_true")
    parser.add_argument("--allow-extra", action="store_true")
    args = parser.parse_args()
    if bool(args.symvers) != bool(args.kernel_config):
        parser.error("Module.symvers and resolved kernel config must be supplied together")
    try:
        verify_modules(args.root, args.release, Path(__file__).with_name("r15-release.modules"),
                       args.allow_extra, args.symvers, args.kernel_config)
        verify_packages(args.root, args.manifest)
        verify_firmware(args.root, args.calibrated, args.allow_extra)
        for rel in EXECUTABLES:
            path = args.root / rel
            regular(path, executable=True)
            elf = Elf(path, {2, 3})
            if elf.interp is not None:
                must(elf.interp == "/lib/ld-musl-mips-sf.so.1", f"{path.name}: unexpected ELF interpreter")
                loader = args.root / elf.interp.lstrip("/")
                must(loader.is_file() and loader.resolve().is_relative_to(args.root.resolve()),
                     f"{path.name}: unavailable image-local musl loader")
        for rel in PROTOCOLS:
            regular(args.root / rel)
        print("MIPS32r2 ELF and netifd protocol paths verified")
    except (ValueError, OSError, KeyError, struct.error) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
