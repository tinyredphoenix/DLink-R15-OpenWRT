#!/usr/bin/env python3
"""Host checks for ODM parsing, DT factory indexes, and 2.4 GHz MAC admission."""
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
from r15_image import verify_board_factory_macs
from importlib.util import module_from_spec, spec_from_file_location

spec = spec_from_file_location("wlan5_fixture", ROOT / "tests/r15-wlan5.py")
wlan5 = module_from_spec(spec)
spec.loader.exec_module(wlan5)


def get_function(source, prefix):
    return re.search(r"^" + prefix + r"\(.*?^}", source, re.M | re.S)[0]


class BoardMac(unittest.TestCase):
    def test_wired_factory_defaults(self):
        patch, = (ROOT / "openwrt-overlay/g6-draft").glob("0002-*")
        added = "\n".join(line[1:] for line in patch.read_text().splitlines()
                          if line.startswith("+") and not line.startswith("+++"))
        helper = get_function(added, "r15_odm_ethernet_macs")
        for addr, want in (
            ("02:00:00:00:00:01", "02:00:00:00:00:01 02:00:00:00:00:02"),
            ("02:19:7E:FF:FF:FF", "02:19:7e:ff:ff:ff 02:19:7f:00:00:00"),
            ("00:00:00:00:00:00", None), ("ff:ff:ff:ff:ff:ff", None),
            ("01:23:45:67:89:ab", None), ("02:00:00:00:00", None),
            ("02:00:00:00:00:aa\n02:00:00:00:00:bb", None),
            ("02:ff:ff:ff:ff:ff", None), ("02:00:00:00:00: 1", None),
            ("02:0g:00:00:00:01", None), ("", None),
        ):
            with self.subTest(addr=addr):
                p = subprocess.run(["sh", "-c", helper + '\nr15_odm_ethernet_macs "$1"',
                                    "fixture", addr], capture_output=True, text=True)
                if want is None:
                    self.assertNotEqual(p.returncode, 0)
                    self.assertEqual(p.stdout, "")
                else:
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(p.stdout.strip(), want)

    def test_exact_four_factory_cell_indexes(self):
        fixture = wlan5.Binding()
        fixture.setUp()
        props = fixture.props
        wifi = "/pcie@18b00000/wifi@1,0"
        wan = "/ethernet-switch@1b000000/ethernet-ports/port@3"
        gmac = "/soc/ethernet@12000"
        props.update({
            ("/aliases", "r15-wifi2g"): wifi.encode() + b"\0",
            (wifi, "compatible"): b"pci10ec,818c\0",
            (wifi, "reg"): struct.pack(">5I", 0x800, 0, 0, 0, 0),
            (wan, "label"): b"wan\0",
            (wan, "reg"): struct.pack(">I", 3),
        })
        for index, node in enumerate((gmac, wan, wifi)):
            if node == wifi:
                props[node, "nvmem-cells"] = struct.pack(">4I", 17, index, 17, 0)
                props[node, "nvmem-cell-names"] = b"mac-address\0r15-mac-base\0"
            else:
                props[node, "nvmem-cells"] = struct.pack(">II", 17, index)
                props[node, "nvmem-cell-names"] = b"mac-address\0"
        verify_board_factory_macs(props)
        for index, node in enumerate((gmac, wan, wifi)):
            with self.subTest(node=node):
                broken = props.copy()
                broken[node, "nvmem-cells"] = struct.pack(">II", 13, index)
                with self.assertRaisesRegex(ValueError, "wrong ODM cell/index"):
                    verify_board_factory_macs(broken)
                broken[node, "nvmem-cells"] = struct.pack(">II", 17, (index + 1) % 3)
                with self.assertRaisesRegex(ValueError, "wrong ODM cell/index"):
                    verify_board_factory_macs(broken)

    def test_production_driver_mac_helpers(self):
        source = (ROOT / "openwrt-overlay/rtl8192fe/main.c").read_text()
        helpers = [get_function(source, "static int " + name) for name in
                   ("rtl92fe_r15_read_mac_cell", "rtl92fe_r15_factory_mac", "rtl92fe_assign_macs")]
        with tempfile.TemporaryDirectory() as tmp:
            c_path, binary = Path(tmp) / "test.c", Path(tmp) / "test"
            c_path.write_text(STUBS + "\n".join(helpers) + SCENARIOS)
            subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-std=c11", "-O2",
                            "-Wall", "-Wextra", "-Werror", str(c_path), "-o", str(binary)],
                           check=True, timeout=30)
            subprocess.run([binary], check=True, timeout=10)


STUBS = r"""
#include <errno.h>
#include <assert.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#define ETH_ALEN 6
#define EPROBE_DEFER 517
#define PCI_DEVFN(s, f) (((s) << 3) | (f))
#define IS_ERR(p) ((uintptr_t)(p) > (uintptr_t)-4096)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define pci_warn(...) ((void)0)
typedef uint8_t u8;
struct device_node { int refs; };
struct device { struct device_node *of_node; };
struct pci_bus { struct device_node *of_node; };
struct pci_dev { struct pci_bus *bus; struct device dev; unsigned devfn; };
static struct device_node host, other, target;
static struct pci_bus bus = {&host};
static bool r15 = true, alias = true;
static int get_error, read_error, allocated, freed, taken, put, fallback;
static u8 base_addr[ETH_ALEN], cell_addr[ETH_ALEN];
static bool read_base;
static size_t cell_size = ETH_ALEN;
static struct nvmem_cell { int x; } cell;

static bool of_machine_is_compatible(const char *name) { assert(!strcmp(name,"dlink,r15-a1")); return r15; }
static struct device_node *of_find_node_by_path(const char *name) {
    assert(!strcmp(name,"r15-wifi2g"));
    if (!alias) return NULL;
    target.refs++; return &target;
}
static struct device_node *of_get_parent(struct device_node *n) { assert(n==&target); host.refs++; return &host; }
static bool of_device_is_available(struct device_node *n) { return n==&target; }
static bool of_device_is_compatible(struct device_node *n, const char *compat) {
    return n==&target && !strcmp(compat,"pci10ec,818c");
}
static void of_node_put(struct device_node *n) { assert(n->refs > 0); n->refs--; }
static struct device_node *pci_device_to_OF_node(struct pci_dev *p) { return p->dev.of_node; }
static struct device_node *pci_bus_to_OF_node(struct pci_bus *b) { return b->of_node; }
static bool pci_is_root_bus(struct pci_bus *b) { return b==&bus; }
static struct nvmem_cell *of_nvmem_cell_get(struct device_node *n,const char *id) {
    assert(n==&target);
    read_base = !strcmp(id, "r15-mac-base");
    assert(read_base || !strcmp(id, "mac-address"));
    if (get_error) return ERR_PTR(get_error);
    taken++; return &cell;
}
static u8 *nvmem_cell_read(struct nvmem_cell *c,size_t *len) {
    assert(c==&cell);
    *len = 0;
    if (read_error) return ERR_PTR(read_error);
    allocated++; *len=cell_size; return read_base ? base_addr : cell_addr;
}
static void nvmem_cell_put(struct nvmem_cell *c) { assert(c==&cell); put++; }
static void kfree(u8 *data) { assert(data==cell_addr || data==base_addr); freed++; }
static bool is_valid_ether_addr(u8 *addr) {
    return !(addr[0]&1) && (addr[0]|addr[1]|addr[2]|addr[3]|addr[4]|addr[5]);
}
static void eth_addr_add(u8 *addr, unsigned int delta) {
    for (int i=ETH_ALEN-1; i>=0 && delta; --i) {
        unsigned int sum=addr[i]+delta;
        addr[i]=sum;
        delta=sum>>8;
    }
}
static int of_get_mac_address(struct device_node *n,u8 *out) {
    (void)n; (void)out; fallback++; return get_error ? get_error : -ENOENT;
}
static void eth_random_addr(u8 *out) { memset(out,0,ETH_ALEN); out[0]=2; out[5]=99; }
static int dev_err_probe(struct device *d,int e,const char *msg) { assert(d && msg); return e; }
"""

SCENARIOS = r"""
static void encode(uint64_t n, u8 *out) {
    for (int i=ETH_ALEN-1;i>=0;i--) { out[i]=n&255; n>>=8; }
}
int main(void) {
    struct pci_dev dev = {&bus, {&target}, PCI_DEVFN(1,0)};
    u8 addr[2][ETH_ALEN] = {{0}};
    for (unsigned first=0; first<256; first+=2) {
        const uint64_t ends[] = {3, 0xffffff, 0xffffffeffd, 0xfffffffffd, 0xffffffffff};
        for (unsigned j=0; j<sizeof(ends)/sizeof(*ends); j++) {
            uint64_t primary = ((uint64_t)first<<40) | ends[j];
            encode(primary, cell_addr);
            encode(primary-2, base_addr);
            assert(!rtl92fe_assign_macs(&dev,addr));
            assert(!memcmp(cell_addr,addr[0],ETH_ALEN));
            assert(is_valid_ether_addr(addr[1]) && (addr[1][0]&2));
            for (int delta=-2; delta<=1; delta++) {
                u8 peer[ETH_ALEN];
                encode(primary+delta,peer);
                assert(memcmp(peer,addr[1],ETH_ALEN)!=0);
            }
        }
    }
    alias=false; assert(rtl92fe_assign_macs(&dev,addr)==-EINVAL);
    alias=true; dev.dev.of_node=&other; assert(rtl92fe_assign_macs(&dev,addr)==-ENODEV);
    dev.dev.of_node=&target; get_error=-EPROBE_DEFER;
    assert(rtl92fe_assign_macs(&dev,addr)==-EPROBE_DEFER);
    get_error=0; read_error=-EIO; assert(rtl92fe_assign_macs(&dev,addr)==-EIO);
    read_error=0; cell_size=5; assert(rtl92fe_assign_macs(&dev,addr)==-EINVAL);
    cell_size=6; memset(cell_addr,0,ETH_ALEN); assert(rtl92fe_assign_macs(&dev,addr)==-EINVAL);
    cell_addr[0]=1; assert(rtl92fe_assign_macs(&dev,addr)==-EINVAL);
    memset(base_addr,0xff,ETH_ALEN); memset(cell_addr,0,ETH_ALEN); cell_addr[5]=1;
    assert(rtl92fe_assign_macs(&dev,addr)==-EINVAL);
    memset(base_addr,0,ETH_ALEN); cell_addr[5]=2;
    assert(rtl92fe_assign_macs(&dev,addr)==-EINVAL);
    base_addr[0]=2; cell_addr[0]=2; cell_addr[5]=3;
    assert(rtl92fe_assign_macs(&dev,addr)==-EINVAL);
    assert(!target.refs && !host.refs && put==taken && freed==allocated && !fallback);
    r15=false;
    assert(!rtl92fe_assign_macs(&dev,addr) && addr[0][5]==99 && addr[1][5]==98);
    assert(fallback==1);
    return 0;
}
"""


if __name__ == "__main__":
    unittest.main()
