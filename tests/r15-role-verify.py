#!/usr/bin/env python3
"""Run the actual profile renderers and live verifier against fake router interfaces."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

A = Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft/automation"
MOCK = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
tool = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(os.environ["R15_MOCK"])
config = json.loads((root / "config.json").read_text())
if tool == "uci":
    if args == ["-X", "show", "network"]:
        print("network.bridge=device\nnetwork.bridge.name='br-lan'")
    elif args in (["show", "wireless"], ["-X", "show", "wireless"]):
        print("wireless.phys5=wifi-device\nwireless.phys2=wifi-device\nwireless.wwan_wds=wifi-iface")
    elif args[:2] == ["-q", "get"] and args[-1] in config:
        print(config[args[-1]])
    else:
        sys.exit(1)
elif tool == "ubus":
    if args == ["call", "network.wireless", "status"]:
        print('{"phys5":{"interfaces":[{"section":"wwan_wds","ifname":"phy0-sta0"}]}}')
    elif len(args) == 3 and args[1].startswith("network.interface."):
        state = not (args[1].endswith(".lan") and (root / "lan-down").exists())
        print(json.dumps({"up": state}))
    else:
        sys.exit(1)
elif tool == "jsonfilter":
    data = json.load(sys.stdin)
    if args[-1] == "@.up":
        print(json.dumps(data["up"]))
    else:
        assert args[-1] == '@.phys5.interfaces[@.section="wwan_wds"].ifname', args
        print(data["phys5"]["interfaces"][0]["ifname"])
elif tool == "iw":
    assert args[:2] == ["dev", "phy0-sta0"], args
    if args[-1] == "info":
        print("\t4addr: on")
    else:
        print("Connected to test")
else:
    raise AssertionError(tool)
'''
WDS = {
    "network.bridge.type": "bridge", "network.bridge.ports": "lan1 lan2 lan3",
    "network.lan.device": "br-lan", "network.lan.proto": "dhcp",
    "wireless.wwan_wds": "wifi-iface", "wireless.wwan_wds.mode": "sta",
    "wireless.wwan_wds.wds": "1", "wireless.wwan_wds.network": "lan",
    "wireless.wwan_wds.device": "phys5", "wireless.phys5.band": "5g",
    "wireless.phys2.band": "2g", "dhcp.lan.ignore": "1", "dhcp.lan.ra": "disabled",
    "dhcp.lan.dhcpv6": "disabled", "dhcp.lan.ndp": "disabled",
}
VLAN = {
    "network.wan_vlan": "device", "network.wan_vlan.name": "wan.100",
    "network.wan_vlan.vid": "100", "network.wan_vlan.type": "8021q",
    "network.wan_vlan.ifname": "wan", "network.wan.device": "wan.100",
    "network.wan.proto": "pppoe", "network.wan6.device": "@wan", "network.wan6.proto": "dhcpv6",
}
with tempfile.TemporaryDirectory(prefix="r15-role-verify-") as tmp:
    root = Path(tmp)
    bindir = root / "bin"
    sysdir = root / "net"
    bridge = sysdir / "br-lan/brif"
    bindir.mkdir()
    bridge.mkdir(parents=True)
    stub = bindir / "stub"
    stub.write_text(MOCK)
    stub.chmod(0o755)
    for tool in ("uci", "ubus", "jsonfilter", "iw"):
        (bindir / tool).symlink_to(stub)
    for port in ("lan1", "lan2", "lan3", "phy0-sta0"):
        (bridge / port).touch()
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", R15_MOCK=str(root))
    verify = root / "verify-network-role.sh"
    verify.write_text((A / verify.name).read_text().replace("/sys/class/net", str(sysdir)))
    for name in ("wds-role.sh", "router-role.sh"):
        shutil.copyfile(A / name, root / name)

    def fixture(role, values, status):
        (root / "config.json").write_text(json.dumps(values))
        run = subprocess.run(["sh", str(verify), role], capture_output=True, text=True, env=env)
        assert run.returncode == status, (run.stdout, run.stderr)

    fixture("wireless-repeater-wds", WDS, 0)  # no WAN bridge member is the valid case
    (bridge / "wan").touch()
    fixture("wireless-repeater-wds", WDS, 1)
    (bridge / "wan").unlink()
    (root / "lan-down").touch()
    fixture("wireless-repeater-wds", WDS, 1)
    (root / "lan-down").unlink()

    device = sysdir / "wan.100"
    device.mkdir()
    (device / "lower_wan").touch()
    fixture("router-vlan-pppoe-ipv6", VLAN, 0)
    for value in ("", "0", "0100", "4095", "arbitrary"):
        fixture("router-vlan-pppoe-ipv6", dict(VLAN, **{"network.wan_vlan.vid": value}), 1)
    fixture("router-vlan-pppoe-ipv6", dict(VLAN, **{"network.wan_vlan.ifname": "lan1"}), 1)
    fixture("router-vlan-pppoe-ipv6", dict(VLAN, **{"network.wan.device": "eth0.100"}), 1)
    (device / "lower_wan").unlink()
    fixture("router-vlan-pppoe-ipv6", VLAN, 1)

    profile = root / "literal.uci"
    text = ("set network.@device[0].name='br-lan'\n"
            "set wireless.radio0.type='mac80211'\n"
            "set wireless.local.device='radio1'\n"
            "set wireless.local.ssid='literal network.@device[0].device=\u0027radio0\u0027'\n")
    profile.write_text(text)
    (root / "config.json").write_text(json.dumps(WDS))
    rendered = subprocess.check_output(["sh", str(A / "render-radio-profile.sh"), str(profile)],
                                       text=True, env=env)
    assert "set wireless.phys5.type" in rendered and "set wireless.local.device='phys2'" in rendered
    assert rendered.splitlines()[-1] == text.splitlines()[-1]
    profile.write_text(rendered)
    rendered = subprocess.check_output(["sh", str(A / "render-bridge-profile.sh"), "fixturebr", str(profile)],
                                       text=True, env=env)
    assert rendered.splitlines()[0] == "set network.fixturebr.name='br-lan'"
    assert rendered.splitlines()[-1] == text.splitlines()[-1]

print("Role verifier fixtures passed: WDS isolation, LAN state, PPPoE VLAN tuple and exact rewrites.")
