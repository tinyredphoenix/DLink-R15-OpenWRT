#!/usr/bin/env python3
"""Exercise the real private staging path with pinned host UCI, never live UCI."""
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

AUTOMATION = Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft/automation"
UCI = os.environ.get("R15_HOST_UCI", shutil.which("uci"))

NETWORK = """
config interface 'loopback'
 option device 'lo'
 option proto 'static'
config device
 option name 'br-lan'
 option type 'bridge'
 list ports 'lan1'
 list ports 'lan2'
 list ports 'lan3'
config interface 'lan'
 option device 'br-lan'
 option proto 'static'
 option ipaddr '192.168.44.1'
 option gateway '192.168.44.254'
 list ip6addr 'fd00:44::1/64'
config interface 'wan'
 option device 'wan'
 option proto 'dhcp'
config interface 'wan6'
 option device 'wan'
 option proto 'dhcpv6'
config interface 'guest'
 option device 'br-guest'
 option proto 'static'
 option ipaddr '172.16.1.1'
"""
WIRELESS = """
config wifi-device 'r5'
 option band '5g'
 option type 'mac80211'
 option country 'US'
 option channel 'auto'
config wifi-device 'r24'
 option band '2g'
 option type 'mac80211'
config wifi-iface 'ap5'
 option device 'r5'
 option mode 'ap'
 option network 'lan'
 option ssid 'private-example'
config wifi-iface 'guest'
 option device 'r24'
 option mode 'ap'
 option network 'guest'
"""
DHCP = """
config dnsmasq
 option domain 'site.example'
config dhcp 'lan'
 option interface 'lan'
 option ignore '0'
 option ra 'relay'
 option dhcpv6 'relay'
 option ndp 'relay'
config dhcp 'guest'
 option interface 'guest'
 option ignore '0'
config odhcpd 'odhcpd'
 option leasetrigger '/custom/site/odhcpd-trigger'
"""
FIREWALL = """
config zone
 option name 'lan'
 list network 'lan'
config zone
 option name 'wan'
 list network 'wan'
 list network 'wan6'
 option masq '1'
config forwarding
 option src 'lan'
 option dest 'wan'
config rule
 option name 'site rule unchanged'
 option src 'lan'
 option dest 'wan'
 option target 'REJECT'
"""


class Ownership(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not UCI:
            raise SystemExit("Set R15_HOST_UCI to a host uci binary")

    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="r15-role-ownership-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.cfg = self.root / "live"
        self.cfg.mkdir()
        self.delta = self.root / "local-delta"
        self.delta.mkdir()
        self.override = self.root / "empty-override"
        self.override.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        ini = self.bin / "uci"
        # In staging, only the shell's explicit paths are used. All other
        # calls (radio discovery and pending check) use the fixture config.
        ini.write_text(f'''#!/bin/sh
case "$1" in
-c) exec {shlex.quote(UCI)} "$@" ;;
*) exec {shlex.quote(UCI)} -c {shlex.quote(str(self.cfg))} -C {shlex.quote(str(self.override))} -t {shlex.quote(str(self.delta))} "$@" ;;
esac
''')
        ini.chmod(0o755)
        for pkg, body in dict(network=NETWORK, wireless=WIRELESS, dhcp=DHCP, firewall=FIREWALL).items():
            (self.cfg / pkg).write_text(body)
        self.env = os.environ | {"PATH": f"{self.bin}:{os.environ['PATH']}"}
        self.txn = self.root / "txn"
        self.txn.mkdir()
        self.work = self.root / "automation"
        shutil.copytree(AUTOMATION, self.work)
        # The fixture enters the same prepare function used by --apply, but
        # cannot start watchdogs, write live files or reload services.
        s = (self.work / "apply-role-profile.sh").read_text()
        prefix = s.split('\ncase "${1:-}" in\n', 1)[0]
        assert "prepare() (" in prefix and "case --watchdog" not in prefix
        self.run_prepare = self.work / "fixture.sh"
        prefix = prefix.replace("config_dir=/etc/config", f"config_dir={shlex.quote(str(self.cfg))}")
        self.run_prepare.write_text(prefix + '''
profile=$1
txn=$2
profile_file="$script_dir/profiles/$profile.uci"
prepare
''')

    def add(self, pkg, value):
        with (self.cfg / pkg).open("a") as handle:
            handle.write(value)

    def prepare(self, profile="router-dhcp-ipv6", reject=None):
        before = {p.name: p.read_bytes() for p in self.cfg.iterdir()}
        r = subprocess.run(["sh", self.run_prepare, profile, self.txn], env=self.env,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual({p.name: p.read_bytes() for p in self.cfg.iterdir()}, before)
        if reject is None:
            self.assertEqual(r.returncode, 0, (r.stderr, r.stdout))
        else:
            self.assertNotEqual(r.returncode, 0, r)
            self.assertIn(reject, r.stderr)
        return r

    def staged(self, key):
        r = subprocess.run([UCI, "-c", self.txn / "staged", "-C", self.override,
                            "-t", self.delta, "-q", "get", key], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    def test_routed_profile_keeps_aps_and_site_state(self):
        self.prepare()
        self.assertIsNone(self.staged("network.lan.gateway"))
        self.assertIsNone(self.staged("network.lan.ip6addr"))
        self.assertEqual(self.staged("network.wan.proto"), "dhcp")
        self.assertEqual(self.staged("network.wan6.proto"), "dhcpv6")
        self.assertEqual(self.staged("dhcp.lan.ndp"), "disabled")
        self.assertEqual(self.staged("dhcp.odhcpd.leasetrigger"), "/custom/site/odhcpd-trigger")
        self.assertEqual(self.staged("wireless.ap5.ssid"), "private-example")
        self.assertEqual(self.staged("network.guest.ipaddr"), "172.16.1.1")
        self.assertEqual((self.txn / "staged/firewall").read_bytes(), (self.cfg / "firewall").read_bytes())

    def test_routed_profiles_clear_previous_vlan_when_not_requested(self):
        self.add("network", "config device 'wan_vlan'\n option name 'wan.999'\n option ifname 'wan'\n")
        self.prepare("router-pppoe-ipv6")
        self.assertEqual(self.staged("network.wan.proto"), "pppoe")
        self.assertEqual(self.staged("network.wan.device"), "wan")
        self.assertIsNone(self.staged("network.wan_vlan"))

    def test_tagged_pppoe_keeps_alias_and_owns_vlan(self):
        self.prepare("router-vlan-pppoe-ipv6")
        self.assertEqual(self.staged("network.wan.device"), "wan.100")
        self.assertEqual(self.staged("network.wan6.device"), "@wan")

    def test_wired_bridge_uses_upstream_dhcp_and_never_changes_firewall(self):
        self.prepare("wired-repeater")
        self.assertEqual(self.staged("network.lan.proto"), "dhcp")
        self.assertIsNone(self.staged("network.lan.gateway"))
        self.assertIsNone(self.staged("network.wan"))
        self.assertIsNone(self.staged("network.wan6"))
        self.assertEqual(self.staged("dhcp.lan.ignore"), "1")
        self.assertEqual(self.staged("dhcp.lan.ra"), "disabled")
        self.assertEqual(self.staged("dhcp.odhcpd.leasetrigger"), "/custom/site/odhcpd-trigger")
        self.assertEqual((self.txn / "staged/firewall").read_bytes(), (self.cfg / "firewall").read_bytes())

    def test_wds_has_just_the_declared_upstream(self):
        self.prepare("wireless-repeater-wds")
        self.assertIsNone(self.staged("network.wan"))
        self.assertEqual(self.staged("wireless.wwan_wds.device"), "r5")
        self.assertEqual(self.staged("wireless.wwan_wds.wds"), "1")

    def test_wds_preserves_site_country_channel_and_rejects_disabled_backhaul_radio(self):
        self.prepare("wireless-repeater-wds")
        self.assertEqual(self.staged("wireless.r5.country"), "US")
        self.assertEqual(self.staged("wireless.r5.channel"), "auto")
        shutil.rmtree(self.txn)
        self.txn.mkdir()
        p = self.cfg / "wireless"
        p.write_text(WIRELESS.replace("option country 'US'", "option country 'US'\n option disabled '1'"))
        self.prepare("wireless-repeater-wds", reject="expected enabled 5 GHz WDS radio")

    def test_refuses_operator_bridge_vlan(self):
        self.add("network", "config bridge-vlan 'old'\n option device 'br-lan'\n option vlan '7'\n")
        self.prepare(reject="network.old overlaps")

    def test_refuses_option_legacy_ifname_overlap(self):
        self.add("network", "config interface 'isolated'\n option ifname 'wan.883'\n")
        self.prepare(reject="network.isolated overlaps")

    def test_refuses_operator_route_bound_to_replaced_wan(self):
        self.add("network", "config route 'special'\n option interface 'wan'\n")
        self.prepare(reject="network.special binds a static route")

    def test_refuses_secondary_lan_dhcp(self):
        self.add("dhcp", "config dhcp 'other'\n option interface 'lan'\n")
        self.prepare(reject="dhcp.other overlaps")

    def test_refuses_active_nonprofile_lan_ap_on_transparent_transition(self):
        self.add("wireless", "config wifi-iface 'extra'\n option mode 'ap'\n option network 'lan'\n")
        self.prepare("bridged-ap", reject="wireless.extra conflicts")

    def test_refuses_conflicting_firewall_zone(self):
        self.add("firewall", "config zone\n option name 'unexpected'\n list network 'wan6'\n")
        self.prepare(reject="also claims a profile interface")

    def test_refuses_absent_wan_masquerade(self):
        p = self.cfg / "firewall"
        p.write_text(FIREWALL.replace("option masq '1'", "option masq '0'"))
        self.prepare(reject="needs wan/wan6 and IPv4 masquerading")


if __name__ == "__main__":
    unittest.main(verbosity=2)
