#!/usr/bin/env python3
"""Validate NAND protection, ramoops reservation, switch mapping, LEDs and keys."""
import argparse
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft"))
from r15_image import BASE, decode_kernel, extract_sysupgrade
from r15_test_fdt import parse_fdt

NAND = "/soc/spi@1a400/flash@0"
PORTS = "/ethernet-switch@1b000000/ethernet-ports"
MDIO = "/ethernet-switch@1b000000/mdio-controller"
RAMOOPS = "/reserved-memory/ramoops@e000000"
GPIO = {0: "/soc/gpio-controller@3300", 1: "/soc/gpio-controller@331c"}
PARTITIONS = (
    (0x0000000, 0x100000, "boot", True),
    (0x0100000, 0x020000, "u-boot-env", False),
    (0x0120000, 0x020000, "u-boot-env2", False),
    (0x0140000, 0x080000, "Config0", True),
    (0x01C0000, 0x080000, "Config1", True),
    (0x0240000, 0x7B20000, "ubi_device", False),
    (0x7D60000, 0x020000, "ODM", True),
)
LEDS = (
    ("power-white", 1, 4, 0, "power"),
    ("power-orange", 0, 6, 4, "power"),
    ("internet-white", 0, 8, 0, "wan"),
    ("internet-orange", 0, 9, 4, "wan"),
    ("wlan2g-white", 0, 20, 0, "wlan-2ghz"),
    ("wlan5g-white", 0, 21, 0, "wlan-5ghz"),
)


def word(*values):
    return struct.pack(f">{len(values)}I", *values)


def cstr(value):
    return value.encode("ascii") + b"\0"


def fixed_layout():
    expected = {
        (NAND, "compatible"): cstr("spi-nand"),
        (NAND, "nand-ecc-strength"): word(6),
        (NAND, "nand-ecc-step-size"): word(512),
        (NAND, "nand-ecc-algo"): cstr("bch"),
        (NAND, "nand-ecc-placement"): cstr("oob"),
        (NAND + "/partitions", "compatible"): cstr("fixed-partitions"),
        (RAMOOPS, "compatible"): cstr("ramoops"),
        (RAMOOPS, "reg"): word(0x0E000000, 0x100000),
        (RAMOOPS, "record-size"): word(0x20000),
        (RAMOOPS, "console-size"): word(0x40000),
        (RAMOOPS, "pmsg-size"): word(0x20000),
        (RAMOOPS, "ecc-size"): word(16),
        ("/aliases", "led-boot"): cstr("/leds/power-orange"),
        ("/aliases", "led-failsafe"): cstr("/leds/power-orange"),
        ("/aliases", "led-upgrade"): cstr("/leds/power-orange"),
        ("/aliases", "led-running"): cstr("/leds/power-white"),
        (PORTS + "/port@9", "reg"): word(9),
        (PORTS + "/port@9/fixed-link", "speed"): word(1000),
        (PORTS + "/port@9/fixed-link", "full-duplex"): b"",
        ("/keys/wps", "linux,code"): word(0x211),
        ("/keys/reset", "linux,code"): word(0x198),
    }
    for off, size, label, ro in PARTITIONS:
        path = f"{NAND}/partitions/partition@{off:x}"
        expected[(path, "label")] = cstr(label)
        expected[(path, "reg")] = word(off, size)
        if ro:
            expected[(path, "read-only")] = b""
    for port, label in enumerate(("lan3", "lan2", "lan1", "wan")):
        expected[(f"{PORTS}/port@{port}", "reg")] = word(port)
        expected[(f"{PORTS}/port@{port}", "label")] = cstr(label)
    for name, _, _, color, function in LEDS:
        expected[("/leds/" + name, "color")] = word(color)
        expected[("/leds/" + name, "function")] = cstr(function)
    return expected


def reference_layout():
    # Stable properties plus phandle identities, not fragile numeric IDs.
    bindings = [((PORTS + "/port@9", "ethernet"), "/soc/ethernet@12000", b"")]
    for port in range(4):
        bindings.append(((f"{PORTS}/port@{port}", "phy-handle"),
                         f"{MDIO}/ethernet-phy@{port}", b""))
    for name, controller, pin, _, _ in LEDS:
        bindings.append((("/leds/" + name, "gpios"), GPIO[controller], word(pin, 1)))
    bindings.extend([
        (("/keys/wps", "gpios"), GPIO[1], word(2, 1)),
        (("/keys/reset", "gpios"), GPIO[1], word(5, 1)),
    ])
    return bindings


def verify_layout(props):
    expected = fixed_layout()
    for field, value in expected.items():
        if props.get(field) != value:
            raise ValueError(f"board topology differs: {field[0]}:{field[1]}")
    actual = {node for (node, name) in props if name == "reg" and
              node.startswith(NAND + "/partitions/") and node.count("/") == NAND.count("/") + 2}
    wanted = {f"{NAND}/partitions/partition@{off:x}" for off, _, _, _ in PARTITIONS}
    if actual != wanted:
        raise ValueError("unexpected fixed NAND partition inventory")
    for off, _, _, ro in PARTITIONS:
        key = (f"{NAND}/partitions/partition@{off:x}", "read-only")
        if (key in props) != ro:
            raise ValueError(f"wrong NAND write protection: {key[0]}")
    for field, controller, suffix in reference_layout():
        phandle = props.get((controller, "phandle"))
        if not phandle or len(phandle) != 4 or phandle == bytes(4):
            raise ValueError(f"missing phandle: {controller}")
        if props.get(field) != phandle + suffix:
            raise ValueError(f"wrong GPIO/PHY reference: {field[0]}:{field[1]}")


def extract_dtb(image):
    with tempfile.TemporaryDirectory(prefix="r15-layout-") as tmp:
        root = Path(tmp)
        extract_sysupgrade(image, root)
        data, _, _, _ = decode_kernel((root / BASE / "kernel").read_bytes())
    offset = max(0, len(data) - 512 * 1024)
    candidates = []
    while (found := data.find(b"\xd0\x0d\xfe\xed", offset)) >= 0:
        offset = found + 4
        if found + 40 > len(data):
            continue
        size, = struct.unpack_from(">I", data, found + 4)
        if size < 40 or size > len(data) - found:
            continue
        remaining = data[found + size:]
        if len(remaining) > 64 or any(remaining):
            continue
        payload = data[found:found+size]
        try:
            props = parse_fdt(payload)
        except ValueError:
            continue
        if props.get(("/", "model")) == cstr("D-Link R15 A1"):
            candidates.append(payload)
    if len(candidates) != 1:
        raise ValueError("expected one exact appended D-Link R15 A1 DTB")
    return candidates[0]


class Fixtures(unittest.TestCase):
    def setUp(self):
        self.props = fixed_layout()
        for i, (path, controller, suffix) in enumerate(reference_layout(), 1):
            handle = self.props.setdefault((controller, "phandle"), word(i))
            self.props[path] = handle + suffix

    def test_expected_contract(self):
        verify_layout(self.props)

    def test_factory_region_protection(self):
        del self.props[(NAND + "/partitions/partition@7d60000", "read-only")]
        with self.assertRaisesRegex(ValueError, "partition@7d60000"):
            verify_layout(self.props)

    def test_switch_reg_mapping(self):
        self.props[(PORTS + "/port@0", "label")] = cstr("lan1")
        with self.assertRaisesRegex(ValueError, "port@0"):
            verify_layout(self.props)

    def test_wrong_gpio(self):
        self.props[("/leds/wlan5g-white", "gpios")] = word(0, 21, 1)
        with self.assertRaisesRegex(ValueError, "wrong GPIO/PHY"):
            verify_layout(self.props)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--image", type=Path)
    variant.add_argument("--dtb", type=Path)
    args = parser.parse_args()
    if args.image or args.dtb:
        try:
            payload = extract_dtb(args.image) if args.image else args.dtb.read_bytes()
            verify_layout(parse_fdt(payload))
            print(f"PASS R15 NAND, ramoops, switch, LED and keys; DTB SHA-256 {hashlib.sha256(payload).hexdigest()}")
        except (OSError, ValueError) as exc:
            parser.exit(1, f"ERROR: {exc}\n")
    else:
        unittest.main(verbosity=2)
