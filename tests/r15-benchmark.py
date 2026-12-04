#!/usr/bin/env python3
"""Host tests for the real endpoint/forwarding benchmark with no traffic."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

BENCH = Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft/automation/g6-benchmark.sh"
WG_KEY = "A" * 43 + "="
OTHER_KEY = "B" * 43 + "="

COMMAND = r'''
import json
import os
from pathlib import Path
import sys

name = Path(sys.argv[0]).name
a = sys.argv[1:]
root = Path(os.environ["FIXTURE"])
fault = os.environ.get("FAULT", "")
if name == "ip":
    assert a[0] in {"-4", "-6"} and a[1:4] == ["-o", "route", "get"], a
    assert a[-2] == "from", a
    host, source = a[4], a[-1]
    hint = {"192.0.2.2": "br-lan", "198.51.100.2": "pppoe-wan",
            "10.0.0.2": "wg0", "2001:db8:2::2": "eth1"}
    if os.environ.get("MODE") == "forwarding":
        iface = os.environ["PEER_IFACE"]
        via = os.environ["R15_GATEWAY"]
    else:
        iface = hint[host]
        via = ""
    if fault == "route_change" and (root / "calls").exists():
        iface = "wrong"
    if fault == "wrong_gateway":
        via = "192.0.2.99"
    gateway = f" via {via}" if via else ""
    print(f"{host} from {source}{gateway} dev {iface} uid 0")
elif name == "iperf3":
    assert a[0] == "-J" and a[3] == "-B", a
    with (root / "calls").open("a") as calls:
        calls.write(json.dumps(a) + "\n")
    if fault == "tcp_fail":
        sys.exit(1)
    if fault == "missing_summary":
        print("{}")
    else:
        print(json.dumps({"end": {"sum_received": {"bytes": 0 if fault == "no_payload" else 100}}}))
elif name == "jsonfilter":
    js = json.loads(Path(a[1]).read_text())
    try:
        print(js["end"]["sum_received"]["bytes"])
    except KeyError:
        sys.exit(1)
elif name == "wg":
    lines = len((root / "calls").read_text().splitlines()) if (root / "calls").exists() else 0
    if fault != "wrong_peer":
        d = 0 if fault == "no_expected_peer_growth" else lines
        print("A" * 43 + "=", 18446744073709550000 + d, 100 + d)
    print("B" * 43 + "=", lines, lines)
elif name == "timeout":
    os.execvp(a[3], a[3:])
elif name in {"ethtool", "cat"}:
    print("fixture")
else:
    sys.exit(125)
'''


class Benchmark(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "output"
        stub = self.root / "stub"
        stub.write_text("#!/usr/bin/env python3\n" + COMMAND)
        stub.chmod(0o755)
        for name in ("cat", "ethtool", "ip", "iperf3", "jsonfilter", "timeout", "wg"):
            (self.root / name).symlink_to(stub)
        self.env = {
            "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
            "FIXTURE": str(self.root), "OUT_DIR": str(self.out), "DURATION": "1",
        }

    def invoke(self, *flags, **env):
        p = subprocess.run(
            ["sh", BENCH, *flags], env=self.env | env, text=True,
            capture_output=True, timeout=15,
        )
        c = self.root / "calls"
        return p, [json.loads(line) for line in c.read_text().splitlines()] if c.exists() else []

    def endpoint(self, lane="LAN"):
        return ({"LAN_HOST": "192.0.2.2", "LAN_SOURCE": "192.0.2.1", "LAN_IFACE": "br-lan"}
                if lane == "LAN" else {"WG_HOST": "10.0.0.2", "WG_SOURCE": "10.0.0.1", "WG_PEER": WG_KEY})

    def forwarding(self, **env):
        return self.invoke("--forwarding", **({
            "MODE": "forwarding", "PEER_HOST": "2001:db8:2::2", "PEER_SOURCE": "2001:db8:1::2",
            "PEER_IFACE": "eth1", "R15_GATEWAY": "2001:db8:1::1",
        } | env))

    def test_no_peers_is_not_success(self):
        p, calls = self.invoke()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("No endpoint", p.stderr)
        self.assertEqual(calls, [])
        self.assertFalse(self.out.exists())

    def test_lan_and_wan_must_route_differently(self):
        p, calls = self.invoke(**self.endpoint(), WAN_HOST="198.51.100.2",
                               WAN_SOURCE="198.51.100.1", WAN_IFACE="br-lan")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("share one", p.stderr)
        self.assertEqual(calls, [])

    def test_endpoint_run_is_explicitly_not_forwarding(self):
        p, calls = self.invoke(**self.endpoint())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("wan not-selected", (self.out / "results.txt").read_text())
        self.assertEqual((self.out / "status.txt").read_text(), "status=endpoint-measured\n")
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(c[4] == "192.0.2.1" for c in calls))
        self.assertEqual(sum("-R" in c for c in calls), 2)
        self.assertEqual(sum("-u" in c for c in calls), 2)

    def test_wrong_forwarding_gateway(self):
        p, calls = self.forwarding(FAULT="wrong_gateway")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(calls, [])

    def test_forwarding_server_not_router(self):
        p, calls = self.forwarding(PEER_HOST="2001:db8:1::1")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(calls, [])

    def test_forwarding_ipv6(self):
        p, calls = self.forwarding()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.out / "status.txt").read_text(), "status=forwarding-measured\n")
        self.assertEqual(len(calls), 4)

    def test_route_change_does_not_complete(self):
        p, calls = self.invoke(**self.endpoint(), FAULT="route_change")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("route changed after", p.stderr)
        self.assertEqual(len(calls), 1)
        self.assertEqual((self.out / "status.txt").read_text(), "status=incomplete\n")

    def test_wrong_wireguard_peer(self):
        p, calls = self.invoke(**self.endpoint("WG"), FAULT="wrong_peer")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(calls, [])

    def test_other_wireguard_peer_growth_not_counted(self):
        p, calls = self.invoke(**self.endpoint("WG"), FAULT="no_expected_peer_growth")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("did not both increase", p.stderr)
        self.assertEqual(len(calls), 1)

    def test_wireguard_growth_above_awk_integer_precision(self):
        p, calls = self.invoke(**self.endpoint("WG"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(calls), 4)
        self.assertNotIn(OTHER_KEY, (self.out / "wg-tcp-forward.wg-after").read_text())

    def test_missing_or_zero_receiver_bytes(self):
        for fault in ("missing_summary", "no_payload"):
            with self.subTest(fault=fault):
                self.env["OUT_DIR"] = str(self.root / fault)
                p, _ = self.invoke(**self.endpoint(), FAULT=fault)
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual((Path(self.env["OUT_DIR"]) / "status.txt").read_text(), "status=incomplete\n")


if __name__ == "__main__":
    unittest.main()
