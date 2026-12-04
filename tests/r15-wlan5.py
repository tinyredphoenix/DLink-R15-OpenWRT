#!/usr/bin/env python3
"""Test the real R15 WLAN5 verifier and the added kernel helpers with host stubs."""
import os
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "openwrt-overlay/g6-draft"))
import r15_image as image  # noqa: E402


def ints(*values):
    return struct.pack(f">{len(values)}I", *values)


class Binding(unittest.TestCase):
    def setUp(self):
        self.host, self.radio, self.provider, self.odm = (
            image.R15_WLAN5_HOST, image.R15_WLAN5_NODE, image.R15_WLAN5_CAL, image.R15_ODM_NODE,
        )
        self.cal = self.provider + "/nvmem-layout/efuse@0"
        self.mac = self.odm + "/nvmem-layout/macaddr@82"
        self.props = {
            ("/aliases", "r15-wifi5g"): self.radio.encode() + b"\0",
            (self.host, "compatible"): b"realtek,rtl9607c-pcie\0",
            (self.host, "#address-cells"): ints(3),
            (self.host, "#size-cells"): ints(2),
            (self.radio, "compatible"): b"pci10ec,8852\0",
            (self.radio, "reg"): ints(0x800, 0, 0, 0, 0),
            (self.radio, "nvmem-cell-names"): b"efuse\0mac-address\0r15-mac-base\0",
            (self.radio, "nvmem-cells"): ints(13, 17, 3, 17, 0),
            (self.provider, "compatible"): b"realtek,rtw89-firmware-nvmem\0",
            (self.provider, "firmware-name"): b"rtw89/r15-8852ae-efuse.bin\0",
            (self.provider, "expected-size"): ints(1536),
            (self.odm, "label"): b"ODM\0",
            (self.odm, "read-only"): b"",
            (self.odm, "reg"): ints(0x7D60000, 0x20000),
            (self.cal, "reg"): ints(0, 1536),
            (self.cal, "phandle"): ints(13),
            (self.mac, "compatible"): b"mac-base\0",
            (self.mac, "reg"): ints(0x82, 6),
            (self.mac, "#nvmem-cell-cells"): ints(1),
            (self.mac, "phandle"): ints(17),
        }
        for parent in (self.provider, self.odm):
            path = parent + "/nvmem-layout"
            self.props[path, "compatible"] = b"fixed-layout\0"
            self.props[path, "#address-cells"] = ints(1)
            self.props[path, "#size-cells"] = ints(1)

    def reject(self, node, name, value, reason):
        self.props[node, name] = value
        with self.assertRaisesRegex(ValueError, reason):
            image.verify_wlan5_binding(self.props)

    def test_expected_binding(self):
        self.props[self.cal, "linux,phandle"] = ints(13)
        image.verify_wlan5_binding(self.props)

    def test_bad_target_alias(self):
        self.reject("/aliases", "r15-wifi5g", b"/pcie@18b00000/wifi@1,0\0", "r15-wifi5g")

    def test_no_alias_from_old_dtb(self):
        del self.props["/aliases", "r15-wifi5g"]
        with self.assertRaisesRegex(ValueError, "r15-wifi5g"):
            image.verify_wlan5_binding(self.props)

    def test_incorrect_pci_id(self):
        self.reject(self.radio, "compatible", b"pci10ec,a85a\0", "compatible mismatch")

    def test_incorrect_pci_function(self):
        self.reject(self.radio, "reg", ints(0x801, 0, 0, 0, 0), ":reg mismatch")

    def test_disabled_host(self):
        self.reject(self.host, "status", b"disabled\0", "disabled")

    def test_calibration_length(self):
        self.reject(self.cal, "reg", ints(0, 1535), ":reg mismatch")

    def test_calibration_filename(self):
        self.reject(self.provider, "firmware-name", b"other.bin\0", "firmware-name mismatch")

    def test_dangling_calibration_phandle(self):
        self.reject(self.radio, "nvmem-cells", ints(99, 17, 3, 17, 0), "nvmem-cells mismatch")

    def test_swapped_cells(self):
        self.reject(self.radio, "nvmem-cells", ints(17, 13, 3, 17, 0), "nvmem-cells mismatch")

    def test_wrong_mac_increment(self):
        self.reject(self.radio, "nvmem-cells", ints(13, 17, 2, 17, 0), "nvmem-cells mismatch")

    def test_duplicate_phandle(self):
        self.reject("/unrelated", "phandle", ints(13), "ambiguous phandle")

    def test_conflicting_legacy_phandle(self):
        self.reject(self.mac, "linux,phandle", ints(42), "ambiguous phandle")

    def test_wrong_mac_offset(self):
        self.reject(self.mac, "reg", ints(0x83, 6), ":reg mismatch")


STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
#define ETH_ALEN 6
#define EPROBE_DEFER 517
#define PCI_DEVFN(s, f) (((s) << 3) | (f))
#define PCI_VENDOR_ID_REALTEK 0x10ec
#define IS_ERR(p) ((uintptr_t)(p) > (uintptr_t)-4096)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define rtw89_info(...) do { } while (0)

struct device { struct device_node *of_node; };
struct device_node { const char *match; bool available; int refs; struct device_node *parent; };
struct pci_bus { bool root; struct device_node *node; };
struct pci_dev { struct pci_bus *bus; struct device_node *node; unsigned devfn, vendor, device; };
struct rtw89_dev { struct device *dev; struct { u8 addr[ETH_ALEN]; } efuse; };

static struct device_node host = {"realtek,rtl9607c-pcie", true, 0, NULL};
static struct device_node other_host = {"realtek,rtl9607c-pcie", true, 0, NULL};
static struct device_node wlan5 = {"pci10ec,8852", true, 0, &host};
static struct device_node other = {"pci10ec,8852", true, 0, &other_host};
static bool machine = true, have_alias = true;
static u32 reg = 0x800;

static bool of_machine_is_compatible(const char *id) { assert(!strcmp(id, "dlink,r15-a1")); return machine; }
static struct device_node *of_find_node_by_path(const char *name)
{
    assert(machine && !strcmp(name, "r15-wifi5g"));
    if (!have_alias) return NULL;
    wlan5.refs++;
    return &wlan5;
}
static struct device_node *of_get_parent(struct device_node *n) { if (n->parent) n->parent->refs++; return n->parent; }
static void of_node_put(struct device_node *n) { if (n) { assert(n->refs > 0); n->refs--; } }
static bool of_device_is_available(struct device_node *n) { return n->available; }
static bool of_device_is_compatible(struct device_node *n, const char *id) { return !strcmp(n->match, id); }
static int of_property_read_u32(struct device_node *n, const char *prop, u32 *out)
{
    assert(n == &wlan5 && !strcmp(prop, "reg"));
    *out = reg;
    return 0;
}
static struct device_node *pci_bus_to_OF_node(struct pci_bus *b) { return b->node; }
static struct device_node *pci_device_to_OF_node(struct pci_dev *p) { return p->node; }
static bool pci_is_root_bus(struct pci_bus *b) { return b->root; }

static struct nvmem_cell { const char *name; } cell;
static int get_err, read_err, acquired, released, freed;
static u8 blob[0x600];
static u8 base_addr[6] = {2, 17, 34, 51, 68, 82};
static u8 mac[6] = {2, 17, 34, 51, 68, 85};
static size_t blob_len = sizeof(blob), mac_len = sizeof(mac);
static struct nvmem_cell *of_nvmem_cell_get(struct device_node *n, const char *name)
{
    assert(n == &wlan5);
    if (get_err) return ERR_PTR(get_err);
    acquired++;
    cell.name = name;
    return &cell;
}
static void *nvmem_cell_read(struct nvmem_cell *c, size_t *len)
{
    assert(c == &cell);
    if (read_err) return ERR_PTR(read_err);
    if (!strcmp(c->name, "efuse")) {
        *len = blob_len;
        return blob;
    }
    if (!strcmp(c->name, "r15-mac-base")) { *len = sizeof(base_addr); return base_addr; }
    assert(!strcmp(c->name, "mac-address"));
    *len = mac_len;
    return mac;
}
static void nvmem_cell_put(struct nvmem_cell *c) { assert(c == &cell); released++; }
static void kfree(const void *ptr) { assert(ptr == mac || ptr == blob || ptr == base_addr); freed++; }
static bool is_valid_ether_addr(const u8 *addr)
{
    return !(addr[0] & 1) && (addr[0] | addr[1] | addr[2] | addr[3] | addr[4] | addr[5]);
}
static void eth_addr_add(u8 *addr, unsigned int delta) {
    for (int i=ETH_ALEN-1; i>=0 && delta; --i) {
        unsigned int sum=addr[i]+delta;
        addr[i]=sum;
        delta=sum>>8;
    }
}
'''

DRIVER_TEST = r'''
static void expect_endpoint(struct pci_dev *p, int expected)
{
    assert(rtw89_pci_r15_wlan5(p) == expected);
    assert(!host.refs && !wlan5.refs);
}

int main(void)
{
    struct pci_bus bus = {true, &host};
    struct pci_dev p = {&bus, &wlan5, PCI_DEVFN(1, 0), PCI_VENDOR_ID_REALTEK, 0x8852};
    expect_endpoint(&p, 1);
    machine = false; have_alias = false;
    expect_endpoint(&p, 0);
    machine = true;
    expect_endpoint(&p, -EINVAL);
    have_alias = true;
    bus.node = &other_host; p.node = &other;
    expect_endpoint(&p, 0);
    bus.node = &host; p.node = NULL;
    expect_endpoint(&p, -ENODEV);
    p.node = &wlan5; p.devfn = PCI_DEVFN(0, 0);
    expect_endpoint(&p, -ENODEV);
    p.devfn = PCI_DEVFN(1, 0); p.device = 0xa85a;
    expect_endpoint(&p, -ENODEV);
    p.device = 0x8852; wlan5.available = false;
    expect_endpoint(&p, -EINVAL);
    wlan5.available = true;
    bus.node = NULL;
    expect_endpoint(&p, -ENODEV);

    struct device d = {.of_node = &wlan5};
    struct rtw89_dev dev = {.dev = &d};
    u8 map[0x600], before[0x600], count[2] = {0, 0};
    memset(map, 0x33, sizeof(map));
    memcpy(before, map, sizeof(map));
    memset(blob, 0xff, sizeof(blob));
    blob[0x222] = 0x80; blob[0x259] = 0;
    blob[0x2ca] = 50; blob[0x2b9] = 31; blob[0x2d0] = 32; blob[0x2d1] = 33;
    assert(rtw89_r15_merge_efuse(map, sizeof(map)-1, blob, sizeof(blob), count) == -EINVAL);
    assert(rtw89_r15_merge_efuse(map, sizeof(map), blob, sizeof(blob)-1, count) == -EINVAL);
    blob[0x259] = 0xff;  /* A-only is never admitted. */
    assert(rtw89_r15_merge_efuse(map, sizeof(map), blob, sizeof(blob), count) == -EINVAL);
    blob[0x259] = 0; blob[0x222] = 0xff;
    assert(rtw89_r15_merge_efuse(map, sizeof(map), blob, sizeof(blob), count) == -EINVAL);
    blob[0x222] = 0x80; blob[0x400] = 0x02;  /* MAC bytes are not permitted here. */
    assert(rtw89_r15_merge_efuse(map, sizeof(map), blob, sizeof(blob), count) == -EINVAL);
    blob[0x400] = 0xff; blob[0x2d1] = 0xff;
    assert(rtw89_r15_merge_efuse(map, sizeof(map), blob, sizeof(blob), count) == -EINVAL);
    assert(!memcmp(map, before, sizeof(map)));
    blob[0x2d1] = 33;
    assert(!rtw89_r15_merge_efuse(map, sizeof(map), blob, sizeof(blob), count));
    assert(count[0] == 1 && count[1] == 1 && map[0x222] == 0x80 && map[0x259] == 0);
    assert(map[0x223] == 0x33 && map[0x400] == 0x33); /* Sentinel keeps OTP. */

    get_err = -EPROBE_DEFER;
    assert(rtw89_r15_efuse_nvmem_overlay(&dev, map, sizeof(map)) == -EPROBE_DEFER);
    assert(rtw89_r15_read_factory_mac(&dev) == -EPROBE_DEFER);
    get_err = 0; read_err = -EIO;
    assert(rtw89_r15_efuse_nvmem_overlay(&dev, map, sizeof(map)) == -EIO);
    assert(rtw89_r15_read_factory_mac(&dev) == -EIO);
    assert(acquired == 2 && released == 2 && freed == 0);
    read_err = 0; memset(dev.efuse.addr, 0xaa, ETH_ALEN);
    mac_len = 5;
    assert(rtw89_r15_read_factory_mac(&dev) == -EINVAL);
    mac_len = 6; mac[0] = 1;
    assert(rtw89_r15_read_factory_mac(&dev) == -EINVAL);
    for (int i = 0; i < ETH_ALEN; i++) assert(dev.efuse.addr[i] == 0xaa);
    memset(mac, 0, ETH_ALEN);
    assert(rtw89_r15_read_factory_mac(&dev) == -EINVAL);
    for (int i = 0; i < ETH_ALEN; i++) assert(dev.efuse.addr[i] == 0xaa);
    memcpy(mac, base_addr, ETH_ALEN);
    eth_addr_add(mac, 3);
    assert(!rtw89_r15_read_factory_mac(&dev));
    assert(!memcmp(dev.efuse.addr, mac, ETH_ALEN));
    blob_len = 1535;
    assert(rtw89_r15_efuse_nvmem_overlay(&dev, map, sizeof(map)) == -EINVAL);
    blob_len = 1536;
    assert(!rtw89_r15_efuse_nvmem_overlay(&dev, map, sizeof(map)));
    assert(acquired == released && freed == acquired - 2);
    memset(base_addr, 0xff, ETH_ALEN); memset(mac, 0, ETH_ALEN); mac[5]=2;
    assert(rtw89_r15_read_factory_mac(&dev) == -EINVAL);
    memset(base_addr, 0, ETH_ALEN); mac[5]=3;
    assert(rtw89_r15_read_factory_mac(&dev) == -EINVAL);
    base_addr[0]=2; mac[0]=2; mac[5]=4;
    assert(rtw89_r15_read_factory_mac(&dev) == -EINVAL);
    return 0;
}
'''


class KernelHelpers(unittest.TestCase):
    def test_actual_patch_helpers(self):
        patch = ROOT / "openwrt-overlay/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch"
        # Compile the added C verbatim, not a reimplementation of the admission logic.
        added = "\n".join(line[1:] for line in patch.read_text().splitlines()
                          if line.startswith("+") and not line.startswith("+++"))
        defines = re.findall(r"^#define RTW89_R15_EFUSE_SIZE .*$", added, re.M)
        blobs = []
        for name in ("rtw89_pci_r15_wlan5", "rtw89_r15_read_mac_cell", "rtw89_r15_read_factory_mac",
                     "rtw89_r15_merge_efuse", "rtw89_r15_efuse_nvmem_overlay"):
            match = re.search(r"^static int " + name + r"\(.*?^}", added, re.M | re.S)
            self.assertIsNotNone(match, name)
            blobs.append(match[0])
        self.assertEqual(len(defines), 1)
        source = "\n".join([STUBS, *defines, *blobs, DRIVER_TEST])
        with tempfile.TemporaryDirectory(prefix="r15-wlan5-test-") as work:
            c_file, binary = Path(work) / "test.c", Path(work) / "test"
            c_file.write_text(source)
            subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-std=c11", "-Wall", "-Wextra",
                            "-Werror", str(c_file), "-o", str(binary)], check=True, timeout=30)
            subprocess.run([binary], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
