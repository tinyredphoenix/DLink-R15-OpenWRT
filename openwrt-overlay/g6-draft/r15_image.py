# SPDX-License-Identifier: GPL-2.0-or-later OR MIT
"""Offline container and kernel envelope checks for the pinned unsigned R15 image."""

import io
import json
import lzma
from pathlib import Path
import re
import struct
import tarfile
import zlib

BASE = "sysupgrade-dlink_r15-a1"
EXPECTED = {f"{BASE}/{name}" for name in ("CONTROL", "kernel", "root")}
MAX_IMAGE = 128 * 1024 * 1024
MAX_KERNEL = 6 * 1024 * 1024
MAX_KERNEL_DECODED = 32 * 1024 * 1024
FWTOOL_TRAILER = struct.Struct(">4sIB3sI")
R15_LOAD_ADDRESS = 0x80100000


def read_fwtool_metadata(image: bytes) -> tuple[int, dict]:
    if len(image) <= 24:
        raise ValueError("Missing fwtool metadata")
    magic, crc, kind, pad, length = FWTOOL_TRAILER.unpack_from(image, len(image) - 16)
    if (magic, kind, pad) != (b"FWx0", 1, bytes(3)):
        raise ValueError("Expected unsigned fwtool metadata trailer")
    if not 24 < length <= min(65536, len(image)):
        raise ValueError("Invalid fwtool metadata length")
    # fwtool stores the running reflected CRC state, without the final XOR.
    if (zlib.crc32(memoryview(image)[:-16]) ^ 0xFFFFFFFF) != crc:
        raise ValueError("fwtool metadata CRC mismatch")
    start = len(image) - length
    tail = image[start:-16]
    if tail[:8] != bytes(8):
        raise ValueError("Invalid fwtool metadata header")
    meta = json.loads(tail[8:])
    if not isinstance(meta, dict) or meta.get("supported_devices") != ["dlink,r15-a1"]:
        raise ValueError("fwtool metadata has the wrong supported device")
    info = meta.get("version")
    if not isinstance(info, dict) or info.get("board") != "dlink_r15-a1" or info.get("target") != "realtek/rtl960x":
        raise ValueError("fwtool metadata has the wrong board or target")
    return start, meta


def extract_sysupgrade(image: Path, out: Path) -> None:
    with image.open("rb") as source:
        raw = source.read(MAX_IMAGE + 1)
    if len(raw) > MAX_IMAGE:
        raise ValueError("Sysupgrade image exceeds transport bounds")
    start, _ = read_fwtool_metadata(raw)
    tar_data = raw[:start]
    if len(tar_data) % 512:
        raise ValueError("Sysupgrade tar is not block aligned")
    members = {}
    directory_count = 0
    end = 0
    with tarfile.open(fileobj=io.BytesIO(tar_data), mode="r:") as archive:
        for item in archive:
            if item.pax_headers or item.offset_data != item.offset + 512:
                raise ValueError("Unsupported extended sysupgrade tar header")
            end = item.offset_data + ((item.size + 511) // 512) * 512
            if item.isdir() and item.name == BASE and item.size == 0:
                directory_count += 1
                if directory_count > 1:
                    raise ValueError("Duplicate sysupgrade directory")
                continue
            if item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or item.name not in EXPECTED:
                raise ValueError(f"Unexpected sysupgrade member: {item.name!r}")
            if item.name in members:
                raise ValueError(f"Duplicate sysupgrade member: {item.name!r}")
            with archive.extractfile(item) as stream:
                members[item.name] = stream.read()
        if len(tar_data) - end < 1024 or any(tar_data[end:]):
            raise ValueError("Missing tar terminator or nonzero data after sysupgrade archive")
    if members.keys() != EXPECTED:
        raise ValueError("Missing expected sysupgrade member")
    ctl = members[f"{BASE}/CONTROL"]
    kernel = members[f"{BASE}/kernel"]
    root = members[f"{BASE}/root"]
    if len(ctl) > 256 or ctl.rstrip(b"\n") != b"BOARD=dlink_r15-a1":
        raise ValueError("Invalid sysupgrade CONTROL")
    if not 64 < len(kernel) <= MAX_KERNEL or kernel[:4] != b"\x27\x05\x19\x56":
        raise ValueError("Invalid sysupgrade kernel member")
    if len(root) < 96 or root[:4] != b"hsqs":
        raise ValueError("Invalid sysupgrade SquashFS member")
    (out / BASE).mkdir()
    for name, payload in members.items():
        (out / name).write_bytes(payload)


def decode_kernel(data: bytes) -> tuple[bytes, str, int, int]:
    if not 64 < len(data) <= MAX_KERNEL:
        raise ValueError("uImage size out of bounds")
    magic, hcrc, _, size, load, entry, dcrc, os, arch, kind, compression = struct.unpack(">7I4B", data[:32])
    if (magic, os, arch, kind, compression) != (0x27051956, 5, 5, 2, 3):
        raise ValueError("Wrong uImage ABI")
    if (load, entry) != (R15_LOAD_ADDRESS, R15_LOAD_ADDRESS):
        raise ValueError("Wrong uImage load or entry address for R15 A1")
    if zlib.crc32(data[:4] + bytes(4) + data[8:64]) != hcrc:
        raise ValueError("uImage header CRC mismatch")
    payload = data[64:]
    if size != len(payload) or zlib.crc32(payload) != dcrc:
        raise ValueError("uImage payload size or CRC mismatch")
    try:
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64 * 1024 * 1024)
        plain = decoder.decompress(payload, max_length=MAX_KERNEL_DECODED + 1)
    except lzma.LZMAError as exc:
        raise ValueError(f"Invalid bounded LZMA_ALONE payload: {exc}") from exc
    if len(plain) > MAX_KERNEL_DECODED or not decoder.eof or decoder.unused_data:
        raise ValueError("uImage LZMA stream exceeds bounds, is truncated, or has trailing data")
    match = re.search(rb"Linux version ([^\s]+)", plain)
    if not match or match[1] != b"6.18.64":
        raise ValueError("Wrong decompressed Linux release")
    return plain, "6.18.64", hcrc, dcrc

R15_WLAN5_HOST = "/pcie@18b20000"
R15_WLAN5_NODE = R15_WLAN5_HOST + "/wifi@1,0"
R15_WLAN5_CAL = "/r15-8852ae-cal"
R15_ODM_NODE = "/soc/spi@1a400/flash@0/partitions/partition@7d60000"


def verify_wlan5_binding(props: dict[tuple[str, str], bytes]) -> int:
    """Verify the board's exact PCI function and both phandle/argument tuples."""
    def exact(node, name, expected):
        if props.get((node, name)) != expected:
            raise ValueError(f"R15 WLAN5 DT {node}:{name} mismatch")

    def cells(node, name, *expected):
        exact(node, name, struct.pack(f">{len(expected)}I", *expected))

    def enabled(node):
        if props.get((node, "status"), b"okay\0") not in (b"okay\0", b"ok\0"):
            raise ValueError(f"R15 WLAN5 DT node disabled: {node}")

    exact("/aliases", "r15-wifi5g", R15_WLAN5_NODE.encode() + b"\0")
    exact(R15_WLAN5_HOST, "compatible", b"realtek,rtl9607c-pcie\0")
    exact(R15_WLAN5_NODE, "compatible", b"pci10ec,8852\0")
    cells(R15_WLAN5_HOST, "#address-cells", 3)
    cells(R15_WLAN5_HOST, "#size-cells", 2)
    cells(R15_WLAN5_NODE, "reg", 0x800, 0, 0, 0, 0)
    exact(R15_WLAN5_CAL, "compatible", b"realtek,rtw89-firmware-nvmem\0")
    exact(R15_WLAN5_CAL, "firmware-name", b"rtw89/r15-8852ae-efuse.bin\0")
    cells(R15_WLAN5_CAL, "expected-size", 0x600)
    exact(R15_ODM_NODE, "label", b"ODM\0")
    exact(R15_ODM_NODE, "read-only", b"")
    cells(R15_ODM_NODE, "reg", 0x7D60000, 0x20000)
    for parent in (R15_WLAN5_CAL, R15_ODM_NODE):
        layout = parent + "/nvmem-layout"
        exact(layout, "compatible", b"fixed-layout\0")
        cells(layout, "#address-cells", 1)
        cells(layout, "#size-cells", 1)
        enabled(layout)
        enabled(parent)
    enabled(R15_WLAN5_NODE)
    enabled(R15_WLAN5_HOST)

    cal = R15_WLAN5_CAL + "/nvmem-layout/efuse@0"
    mac = R15_ODM_NODE + "/nvmem-layout/macaddr@82"
    cells(cal, "reg", 0, 0x600)
    if (cal, "#nvmem-cell-cells") in props:
        cells(cal, "#nvmem-cell-cells", 0)
    cells(mac, "reg", 0x82, 6)
    exact(mac, "compatible", b"mac-base\0")
    cells(mac, "#nvmem-cell-cells", 1)
    enabled(cal)
    enabled(mac)

    handles = {}
    by_node = {}
    for (node, name), raw in props.items():
        if name not in ("phandle", "linux,phandle"):
            continue
        if len(raw) != 4:
            raise ValueError(f"R15 WLAN5 DT malformed phandle: {node}")
        ref, = struct.unpack(">I", raw)
        if (ref in (0, 0xFFFFFFFF) or handles.get(ref, node) != node or
                by_node.get(node, ref) != ref):
            raise ValueError(f"R15 WLAN5 DT ambiguous phandle: {node}")
        handles[ref] = node
        by_node[node] = ref
    if cal not in by_node or mac not in by_node:
        raise ValueError("R15 WLAN5 DT factory cells have no phandle")
    exact(R15_WLAN5_NODE, "nvmem-cell-names", b"efuse\0mac-address\0r15-mac-base\0")
    cells(R15_WLAN5_NODE, "nvmem-cells", by_node[cal], by_node[mac], 3, by_node[mac], 0)
    return by_node[mac]


def verify_board_factory_macs(props: dict[tuple[str, str], bytes]) -> None:
    """Require the ODM cell and all four intended R15 factory indexes."""
    mac = verify_wlan5_binding(props)
    wifi2 = "/pcie@18b00000/wifi@1,0"
    wan = "/ethernet-switch@1b000000/ethernet-ports/port@3"
    gmac = "/soc/ethernet@12000"
    for node, name, value in (
        ("/aliases", "r15-wifi2g", wifi2.encode() + b"\0"),
        (wifi2, "compatible", b"pci10ec,818c\0"),
        (wifi2, "reg", struct.pack(">5I", 0x800, 0, 0, 0, 0)),
        (wan, "label", b"wan\0"),
        (wan, "reg", struct.pack(">I", 3)),
    ):
        if props.get((node, name)) != value:
            raise ValueError(f"R15 factory MAC DT {node}:{name} mismatch")
    for node in (gmac, wan, wifi2, "/pcie@18b00000"):
        if props.get((node, "status"), b"okay\0") not in (b"okay\0", b"ok\0"):
            raise ValueError(f"R15 factory MAC DT node disabled: {node}")
    for node, index in ((gmac, 0), (wan, 1), (wifi2, 2)):
        names = b"mac-address\0"
        arguments = (mac, index)
        if node == wifi2:
            names += b"r15-mac-base\0"
            arguments += (mac, 0)
        if (props.get((node, "nvmem-cell-names")) != names or
                props.get((node, "nvmem-cells")) != struct.pack(f">{len(arguments)}I", *arguments)):
            raise ValueError(f"R15 factory MAC DT wrong ODM cell/index at {node}")


R15_BOOTARGS = (
    b"earlycon ubi.mtd=ubi_device ubi.block=0,ubi_r0 root=/dev/ubiblock0_2 "
    b"oops=panic panic=3\0"
)


def verify_r15_bootargs(value: bytes) -> None:
    if value != R15_BOOTARGS:
        raise ValueError("R15 /chosen bootargs do not match the root and crash policy")
