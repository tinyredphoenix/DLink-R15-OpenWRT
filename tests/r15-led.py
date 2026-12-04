#!/usr/bin/env python3
"""Offline R15 LED decisions. Uses a host jsonfilter; never queries a router."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "openwrt-overlay/target/linux/realtek/rtl960x/base-files/usr/sbin/r15-led"


class Led(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if shutil.which("jsonfilter") is None:
            raise SystemExit("Put a host jsonfilter binary on PATH before running the LED tests")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="r15-led-fixtures-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.net = self.root / "net"
        self.net.mkdir()
        self.led = self.root / "leds"
        self.led.mkdir()
        self.db = self.root / "data.json"
        self.uci = {}
        self.ubus = {}
        self.iw = {}
        self.source = self.root / "functions"
        contents = SRC.read_text().split("\n. /lib/functions.sh", 1)[0] + "\n"
        contents = contents.replace("LED_SYS=/sys/class/leds", f"LED_SYS={shlex.quote(str(self.led))}")
        contents = contents.replace("NET_SYS=/sys/class/net", f"NET_SYS={shlex.quote(str(self.net))}")
        self.source.write_text(contents)
        self.stub = self.bin / "stub"
        self.stub.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
base = Path(os.environ['R15_LED_FIXTURE'])
with (base / 'data.json').open() as stream:
    db = json.load(stream)
command = Path(sys.argv[0]).name
args = sys.argv[1:]
if command == 'ping' or command == 'ip':
    with (base / 'unexpected-network-tool').open('a') as out:
        print(command, file=out)
    sys.exit(2)
if command == 'uci':
    value = db['uci'].get(args[-1])
elif command == 'ubus':
    value = db['ubus'].get(args[-2])
else:
    value = db['iw'].get(' '.join(args))
if value is None:
    sys.exit(1)
print(value if isinstance(value, str) else json.dumps(value))
""")
        self.stub.chmod(0o755)
        for cmd in ("uci", "ubus", "iw", "ip", "ping"):
            (self.bin / cmd).symlink_to(self.stub)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                        R15_LED_FIXTURE=str(self.root))

    def shell(self, command):
        self.db.write_text(json.dumps(dict(uci=self.uci, ubus=self.ubus, iw=self.iw)))
        result = subprocess.run(["sh", "-c", f'. "$1"; {command}', "sh", str(self.source)],
                                env=self.env, text=True, capture_output=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "unexpected-network-tool").exists())
        return result.stdout.strip()

    def port(self, name, carrier=1, wifi=False, member=False):
        port = self.net / name
        port.mkdir(exist_ok=True)
        (port / "carrier").write_text(f"{carrier}\n")
        if wifi:
            (port / "phy80211").mkdir(exist_ok=True)
        if member:
            brif = self.net / "br-lan/brif"
            brif.mkdir(parents=True, exist_ok=True)
            (brif / name).mkdir(exist_ok=True)

    def wan(self, name, proto, status):
        self.port("wan")
        self.uci |= {f"network.{name}": "interface", f"network.{name}.proto": proto}
        self.ubus[f"network.interface.{name}"] = status

    def wds(self):
        uci_prefix = "wireless.wwan_wds"
        self.uci |= {uci_prefix: "wifi-iface", f"{uci_prefix}.mode": "sta",
                     f"{uci_prefix}.network": "lan", f"{uci_prefix}.device": "radio0",
                     f"{uci_prefix}.wds": "1"}
        self.port("phy0-sta0", wifi=True, member=True)
        self.ubus["network.wireless"] = {
            "radio0": {"interfaces": [{"section": "some_other_vif", "ifname": "phy0-ap0"},
                                      {"section": "wwan_wds", "ifname": "phy0-sta0"}]}}
        self.iw["dev phy0-sta0 info"] = "Interface phy0-sta0\n\ttype managed\n\t4addr: on"
        self.iw["dev phy0-sta0 link"] = "Connected to 00:00:00:00:00:00 (on phy0-sta0)"

    def make_led(self, name, trigger="none [timer] netdev", brightness="0", maximum="1"):
        path = self.led / name
        path.mkdir(exist_ok=True)
        for file, val in dict(trigger=trigger, brightness=brightness, max_brightness=maximum,
                              delay_on="100", delay_off="700").items():
            (path / file).write_text(val + "\n")
        return path

    def test_dhcp_static_pppoe_and_vlan_use_configured_wan_route(self):
        for proto in ("dhcp", "static", "pppoe"):
            for device in ("wan", "wan.100"):
                self.uci["network.wan.device"] = device
                self.wan("wan", proto, {"up": True, "route": [
                    {"target": "0.0.0.0", "mask": 0, "table": 100, "type": 1},
                ]})
                self.assertEqual(self.shell("observe_uplink"), "routed-ready")
        self.port("wan", carrier=0)
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")

    def wifi_wan(self, name="wwan", up=True, route=True):
        self.wan(name, "dhcp", {"up": up, "l3_device": "phy1-sta0",
                               "route": [{"target": "::" if name == "wwan6" else "0.0.0.0",
                                          "mask": 0}] if route else []})
        self.port("phy1-sta0", wifi=True)
        self.iw["dev phy1-sta0 info"] = "Interface phy1-sta0\n\ttype managed"
        self.iw["dev phy1-sta0 link"] = "Connected to 00:00:00:00:00:00 (on phy1-sta0)"

    def test_wifi_uplink_overrides_missing_or_pending_wired_link(self):
        self.wan("wan", "dhcp", {"up": False})
        self.wifi_wan()
        for carrier in (0, 1):
            self.port("wan", carrier=carrier)
            self.assertEqual(self.shell("observe_uplink"), "routed-wifi-ready")
        self.wan("wan", "dhcp", {"up": True, "route": [{"target": "0.0.0.0", "mask": 0}]})
        self.assertEqual(self.shell("observe_uplink"), "routed-ready")

    def test_wifi_uplink_requires_associated_station_and_current_route(self):
        self.wifi_wan("wwan6", route=False)
        self.assertEqual(self.shell("observe_uplink"), "routed-wifi-associated")
        self.wifi_wan("wwan6")
        self.assertEqual(self.shell("observe_uplink"), "routed-wifi-ready")
        self.iw["dev phy1-sta0 link"] = "Not connected."
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")
        self.wifi_wan("wwan6")
        self.iw["dev phy1-sta0 info"] = "Interface phy1-sta0\n\ttype AP"
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")

    def test_wifi_associated_without_default_uses_solid_amber(self):
        white = self.make_led("white:wan", brightness="1")
        amber = self.make_led("amber:wan")
        self.shell("reconcile_uplink routed-wifi-associated")
        self.assertEqual((white / "brightness").read_text(), "0\n")
        self.assertEqual((amber / "brightness").read_text(), "1\n")

    def test_ipv6_only_default_is_sufficient(self):
        self.wan("wan6", "dhcpv6", {"up": True, "route": [{"target": "::", "mask": 0}]})
        self.assertEqual(self.shell("observe_uplink"), "routed-ready")

    def test_inactive_or_blackhole_default_and_wrong_mask_do_not_count(self):
        for entry in ({"up": False, "route": [{"target": "::", "mask": 0}]},
                      {"up": True, "route": [{"target": "::", "mask": 16}]},
                      {"up": True, "route": [{"target": "::", "mask": 0, "type": 6}]},
                      {"up": True, "route": [{"target": "10.0.0.0", "mask": 0}]},
                      {"up": True, "inactive": {"route": [{"target": "::", "mask": 0}]}}):
            self.wan("wan", "static", entry)
            self.assertEqual(self.shell("observe_uplink"), "routed-carrier-only")

    def test_bridged_ap_or_wired_repeater_needs_live_wan_bridge_carrier(self):
        self.uci["network.lan.proto"] = "dhcp"
        self.ubus["network.interface.lan"] = {"up": True, "route": [{"target": "::", "mask": 0}]}
        self.port("wan")
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")
        self.port("wan", member=True)
        self.assertEqual(self.shell("observe_uplink"), "wired-carrier")
        self.port("wan", carrier=0, member=True)
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")

    def test_wds_needs_exact_station_membership_four_addr_and_association(self):
        self.wds()
        self.assertEqual(self.shell("observe_uplink"), "wds-associated")
        link = self.iw["dev phy0-sta0 link"]
        self.iw["dev phy0-sta0 link"] = "Not connected."
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")
        self.iw["dev phy0-sta0 link"] = link
        self.iw["dev phy0-sta0 info"] = self.iw["dev phy0-sta0 info"].replace("4addr: on", "4addr: off")
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")
        self.iw["dev phy0-sta0 info"] = self.iw["dev phy0-sta0 info"].replace("4addr: off", "4addr: on")
        (self.net / "br-lan/brif/phy0-sta0").rmdir()
        self.assertEqual(self.shell("observe_uplink"), "no-uplink")

    def test_wired_and_wireless_uplink_conflict_is_not_ready(self):
        self.wds()
        self.port("wan", member=True)
        self.assertEqual(self.shell("observe_uplink"), "conflicting-topology")
        self.wan("wan", "dhcp", {"up": True, "route": [{"target": "::", "mask": 0}]})
        self.assertEqual(self.shell("observe_uplink"), "conflicting-topology")

    def test_ap_lamps_report_operating_band_not_sta_or_unavailable_channel(self):
        for name, mode, chan, freq in (("phy0-ap0", "AP", 36, 5180),
                                      ("phy1-ap0", "AP", 6, 2437),
                                      ("phy0-sta0", "managed", 36, 5180),
                                      ("phy2-ap0", "AP", 5, 5975)):
            self.port(name, wifi=True)
            self.iw[f"dev {name} info"] = f"\ttype {mode}\n\tchannel {chan} ({freq} MHz), width: 20 MHz"
        self.assertEqual(self.shell("observe_aps"), "on on")
        self.port("phy1-ap0", carrier=0)
        self.iw["dev phy0-ap0 info"] = "\ttype AP"
        self.assertEqual(self.shell("observe_aps"), "off off")

    def test_same_desired_state_repairs_external_trigger_and_max_brightness(self):
        white = self.make_led("white:wan", trigger="none timer [netdev]", maximum="7")
        amber = self.make_led("amber:wan", brightness="1")
        self.shell("reconcile_uplink routed-ready")
        self.assertEqual((white / "trigger").read_text(), "none\n")
        self.assertEqual((white / "brightness").read_text(), "7\n")
        self.assertEqual((amber / "brightness").read_text(), "0\n")
        # Emulate sysfs readback followed by a competing write/reprobe.
        (white / "trigger").write_text("none timer [netdev]\n")
        (white / "brightness").write_text("0\n")
        self.shell("reconcile_uplink routed-ready")
        self.assertEqual((white / "brightness").read_text(), "7\n")

    def test_timer_parameters_reconciled_without_reset_of_live_trigger(self):
        light = self.make_led("amber:wan")
        self.shell("led_apply amber:wan blink")
        self.assertEqual((light / "trigger").read_text(), "none [timer] netdev\n")
        self.assertEqual((light / "delay_on").read_text(), "500\n")
        self.assertEqual((light / "delay_off").read_text(), "500\n")

    def test_two_consecutive_samples_debounce_transition(self):
        result = self.shell("""
            shown_uplink=routed-ready; previous_uplink=routed-ready
            for next in no-uplink routed-ready no-uplink no-uplink; do
                debounce_uplink "$next"
                echo "$shown_uplink"
            done
        """)
        self.assertEqual(result.splitlines(), ["routed-ready"] * 3 + ["no-uplink"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
