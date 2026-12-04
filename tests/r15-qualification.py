#!/usr/bin/env python3
"""Exercise the real qualification runner with synthetic netifd and sysfs."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

AUTOMATION = (
    Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft/automation"
)

STUB = r'''#!/usr/bin/env python3
import fcntl
import json
import os
from pathlib import Path
import signal
import sys

command = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(os.environ["FIXTURE"])
sysfs = root / "sys"
state_path = root / "state.json"
s = json.loads(state_path.read_text())
pci, pci5 = map(Path, s["pci"])
pci_driver = sysfs / "bus/pci/drivers/rtl8192fe"
module = sysfs / "module/rtl8192fe"
delta, config = s["delta"], s["config"]

def mutation(line):
    with (root / "mutations").open("a") as f:
        print(line, file=f)

def save():
    state_path.write_text(json.dumps(s))

def emit(value):
    if isinstance(value, bool):
        value = "true" if value else "false"
    print(value)

if command == "id":
    print("0")
elif command == "flock":
    if s["locked"]:
        sys.exit(1)
    fcntl.flock(int(args[-1]), fcntl.LOCK_EX | fcntl.LOCK_NB)
elif command == "timeout":
    os.execvp(args[3], args[3:])
elif command == "sleep":
    pass
elif command == "uci":
    if args[0] == "-X":
        for key in config:
            if key.endswith(".band"):
                print(f"{key.removesuffix('.band')}=wifi-device")
    elif args[:2] == ["-q", "get"]:
        val = delta.get(args[2], config.get(args[2]))
        if val is None:
            sys.exit(1)
        emit(val)
    elif args[0] == "changes":
        for key, value in delta.items():
            if len(args) == 1 or key.startswith(args[1] + "."):
                print(f"{key}={value}")
    elif args[0] == "set":
        mutation("set " + args[1])
        key, value = args[1].split("=", 1)
        if s["fault"] in {"set_htmode", "lost_log"} and key.endswith(".htmode"):
            if s["fault"] == "lost_log":
                logfile = root / "out/restore.log"
                logfile.unlink()
                logfile.mkdir()
            sys.exit(1)
        delta[key] = value
        save()
        if s["fault"] == "signal":
            os.kill(os.getppid(), signal.SIGTERM)
    elif args[0] == "revert":
        mutation("revert " + args[1])
        if s["fault"] == "revert":
            sys.exit(1)
        del delta[args[1]]
        save()
    else:
        sys.exit(125)
elif command == "ubus":
    if args[3:5] == ["network", "reload"]:
        mutation("reload")
        effective = config | delta
        s["runtime"] = {
            k.split(".")[-1]: effective[k] for k in effective
            if k in {"wireless.radio_a.channel", "wireless.radio_a.htmode"}
        }
        save()
    elif args[3] == "network.wireless":
        op = args[4]
        radio = json.loads(args[5])["device"]
        assert radio == "radio_a", args
        if op == "status":
            iface = {"ifname": f"phy{s['phy']}-ap0", "config": {"mode": s["mode"]}}
            print(json.dumps({radio: {"up": s["up"], "pending": False,
                                      "config": s["runtime"], "interfaces": [iface]}}))
        else:
            mutation(op + " " + radio)
            s["up"] = op == "up"
            save()
    else:
        sys.exit(125)
elif command == "jsonfilter":
    s = json.load(sys.stdin)
    fields = args[1].removeprefix("@.").replace("[*]", ".*").split(".")
    values = [s]
    for key in fields:
        values = [
            value for obj in values
            for value in (obj if key == "*" else [obj[key]] if key in obj else [])
        ]
    if not values:
        sys.exit(1)
    for val in values:
        emit(val)
elif command == "rmmod":
    mutation("rmmod")
    if s["fault"] == "rmmod":
        sys.exit(1)
    (pci / "driver").unlink()
    pp = pci / "ieee80211" / f"phy{s['phy']}"
    (pp / "device").unlink()
    pp.rmdir()
    module.rmdir()
elif command == "modprobe":
    mutation("modprobe")
    if s["fault"] == "modprobe":
        sys.exit(1)
    module.mkdir()
    (pci / "driver").symlink_to(pci_driver)
    s["phy"] += 2
    pp = pci / "ieee80211" / f"phy{s['phy']}"
    pp.mkdir()
    (pp / "device").symlink_to(pci)
    save()
elif command == "iw":
    print("phy#91\n\tInterface unrelated\n\t\tchannel 6 (2437 MHz), width: 20 MHz, center1: 2437 MHz")
    p = s["phy"]
    ch = int(s["runtime"].get("channel", 6))
    freq = 2407 + ch * 5
    htmode = s["runtime"].get("htmode", "HT20")
    w = 20 if htmode == "HT20" else 40
    center = freq + (10 if htmode == "HT40+" else -10 if htmode == "HT40-" else 0)
    if s["fault"] == "other_ifname" and s["runtime"].get("channel") == "1":
        pif = "other"
    else:
        pif = f"phy{p}-ap0"
    print(f"phy#{p}\n\tInterface {pif}\n\t\tchannel {ch} ({freq} MHz), width: {w} MHz, center1: {center} MHz")
elif command == "dmesg":
    mutated = (root / "mutations").exists()
    if not (mutated and s["fault"] == "wrap"):
        print("[ 0.000000] Boot")
    if mutated:
        print("[ 0.000000] " + ("BUG: broken" if s["fault"] == "dmesg" else "Reloaded"))
        if s["fault"] == "aer":
            (pci5 / "aer_dev_correctable").write_text("Receiver Error 2\nTOTAL_ERR_COR 2\n")
else:
    sys.exit(125)
'''


class Qualification(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        stub = self.bin / "stub"
        stub.write_text("#!/usr/bin/env python3\n" + STUB)
        stub.chmod(0o755)
        for cmd in (
            "dmesg", "flock", "id", "iw", "jsonfilter", "modprobe",
            "rmmod", "sleep", "timeout", "ubus", "uci",
        ):
            (self.bin / cmd).symlink_to(stub)
        self.sys = self.root / "sys"
        (self.sys / "module/rtl8192fe").mkdir(parents=True)
        (self.sys / "bus/pci/devices").mkdir(parents=True)
        (self.root / "board").write_text("dlink,r15-a1\n")
        (self.root / "boot_id").write_text("fixture-boot\n")
        self.role = self.root / "role"
        self.role.mkdir()
        self.pci2 = self.endpoint("0000", "0x818c", "rtl8192fe", "phy0")
        self.pci5 = self.endpoint("0001", "0x8852", "rtw89_8852ae", "phy1")
        self.state = {
            "pci": list(map(str, (self.pci2, self.pci5))),
            "phy": 0, "up": True, "locked": False, "mode": "ap", "fault": "",
            "runtime": {}, "delta": {},
            "config": {
                "wireless.radio_a.band": "2g", "wireless.radio_a.type": "mac80211",
                "wireless.radio_a.path": "soc/pci0000:00/0000:00:00.0",
                "wireless.radio_b.band": "5g", "wireless.radio_b.type": "mac80211",
                "wireless.radio_b.path": "platform/soc/pci0001:00/0001:00:00.0",
            },
        }
        script = (AUTOMATION / "r15-datapath-qualify.sh").read_text()
        for name, value in {
            "script_dir": AUTOMATION, "sys": self.sys, "board_file": self.root / "board",
            "boot_id_file": self.root / "boot_id", "state_dir": self.role,
        }.items():
            line = next(line for line in script.splitlines() if line.startswith(name + "="))
            script = script.replace(line + "\n", f"{name}={shlex.quote(str(value))}\n", 1)
        self.script = self.root / "qualify"
        self.script.write_text(script)

    def endpoint(self, domain, ident, driver, phy):
        bdf = f"{domain}:00:00.0"
        pci = self.sys / "devices/platform/soc" / f"pci{domain}:00" / bdf
        phy_dir = pci / "ieee80211" / phy
        phy_dir.mkdir(parents=True)
        (phy_dir / "device").symlink_to(pci)
        driver_dir = self.sys / "bus/pci/drivers" / driver
        driver_dir.mkdir(parents=True, exist_ok=True)
        (pci / "driver").symlink_to(driver_dir)
        (pci / "vendor").write_text("0x10ec\n")
        (pci / "device").write_text(ident + "\n")
        (self.sys / "bus/pci/devices" / bdf).symlink_to(pci)
        for name, label in {"correctable": "COR", "nonfatal": "NONFATAL", "fatal": "FATAL"}.items():
            (pci / f"aer_dev_{name}").write_text(f"Error with spaces 0\nTOTAL_ERR_{label} 0\n")
        return pci

    def run_cycle(self, *flags, **override):
        state_file = self.root / "state.json"
        state_file.write_text(json.dumps(self.state))
        out = self.root / "out"
        env = os.environ | {
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "FIXTURE": str(self.root),
            "OUT_DIR": str(out), "RELOAD_COUNT": "1", "CHANNELS_2G": "1 11",
        } | override
        result = subprocess.run(
            ["sh", self.script, "--radio24-cycle", *flags],
            env=env, capture_output=True, text=True, timeout=20,
        )
        log = "".join(p.read_text() for p in sorted(out.glob("*.log")) if p.is_file())
        mut = self.root / "mutations"
        return result.returncode, result.stderr + log, mut.read_text() if mut.exists() else ""

    def assert_cycle_passes(self, *flags):
        rc, info, mut = self.run_cycle(*flags)
        self.assertEqual(rc, 0, info)
        self.assertIn("PASS 2.4 GHz", info)
        self.assertEqual(mut.count("rmmod\n"), 1)
        self.assertNotIn("noscan", mut)
        final = json.loads((self.root / "state.json").read_text())
        self.assertTrue(final["up"])
        self.assertEqual(final["phy"], 2)
        self.assertEqual(final["delta"], {})
        self.assertEqual(final["runtime"], self.state["runtime"])

    def test_default_ht20_with_original_mode(self):
        self.state["runtime"] = {"channel": "6", "htmode": "HT40-"}
        self.state["config"].update({
            "wireless.radio_a.channel": "6", "wireless.radio_a.htmode": "HT40-",
        })
        self.assert_cycle_passes()
        self.assertFalse((self.root / "out/channel-6-HT40+.txt").exists())

    def test_opt_in_ht40_and_restore_absent_options(self):
        self.assert_cycle_passes("--ht40")
        self.assertTrue((self.root / "out/channel-6-HT40+.txt").is_file())
        self.assertTrue((self.root / "out/channel-6-HT40-.txt").is_file())

    def fail_before_mutation(self, expected, *flags, **override):
        rc, info, mut = self.run_cycle(*flags, **override)
        self.assertNotEqual(rc, 0, info)
        self.assertIn(expected, info)
        self.assertEqual(mut, "")

    def test_missing_path_never_falls_back(self):
        del self.state["config"]["wireless.radio_a.path"]
        self.fail_before_mutation("2g UCI path")

    def test_duplicate_band_is_rejected(self):
        self.state["config"]["wireless.radio_c.band"] = "2g"
        self.fail_before_mutation("exactly one mac80211 2g")

    def test_unexpected_second_binding(self):
        self.endpoint("0003", "0x818c", "rtl8192fe", "phy3")
        self.fail_before_mutation("2g UCI path")

    def test_wrong_phy_binding(self):
        (self.pci2 / "ieee80211/phy0/device").unlink()
        (self.pci2 / "ieee80211/phy0/device").symlink_to(self.pci5)
        self.fail_before_mutation("2g PHY")

    def test_pending_edit(self):
        self.state["delta"]["network.wan.proto"] = "pppoe"
        self.fail_before_mutation("pending UCI")

    def test_active_role(self):
        (self.role / "active").write_text("txn.fixture")
        self.fail_before_mutation("active role")

    def test_held_lock(self):
        self.state["locked"] = True
        self.fail_before_mutation("holds the lock")

    def test_bad_channel_input(self):
        self.fail_before_mutation("Usage:", CHANNELS_2G="1 1")

    def test_reject_coexistence_bypass(self):
        self.state["config"]["wireless.radio_a.noscan"] = "1"
        self.fail_before_mutation("Disable noscan", "--ht40")

    def test_no_channel_changes_on_wds_sta(self):
        self.state["mode"] = "sta"
        self.fail_before_mutation("AP-only")

    def test_incomplete_aer_with_unrelated_pci_present(self):
        self.endpoint("0003", "0x1234", "other", "phy3")
        (self.pci5 / "aer_dev_fatal").unlink()
        self.fail_before_mutation("Incomplete AER evidence")

    def test_malformed_aer_total_is_rejected(self):
        (self.pci2 / "aer_dev_fatal").write_text("TOTAL_ERR_FATAL 0\nTOTAL_ERR_FATAL 0\n")
        self.fail_before_mutation("Incomplete AER evidence")

    def failure_with_restore(self, fault, expected):
        self.state["fault"] = fault
        rc, info, mut = self.run_cycle()
        self.assertNotEqual(rc, 0, info)
        self.assertIn(expected, info)
        self.assertIn("up radio_a", mut)
        final = json.loads((self.root / "state.json").read_text())
        self.assertTrue(final["up"])
        self.assertEqual(final["delta"], {})
        self.assertEqual(final["runtime"], self.state["runtime"])

    def test_partial_uci_write(self):
        self.failure_with_restore("set_htmode", "Restored radio")

    def test_lost_cleanup_log_does_not_prevent_restore(self):
        self.failure_with_restore("lost_log", "Restored radio")

    def test_term_after_staging_restores(self):
        self.failure_with_restore("signal", "Restored radio")

    def test_rmmod_fails(self):
        self.failure_with_restore("rmmod", "Restored radio")
        self.assertNotIn("modprobe", (self.root / "mutations").read_text())

    def test_wrong_active_interface(self):
        self.failure_with_restore("other_ifname", "Not all live radio_a interfaces")

    def test_error_at_same_kernel_timestamp(self):
        self.failure_with_restore("dmesg", "Kernel error signature")

    def test_wrapped_dmesg(self):
        self.failure_with_restore("wrap", "ring changed or wrapped")

    def test_only_five_ghz_aer_changes(self):
        self.failure_with_restore("aer", "AER evidence changed")

    def test_failed_restore_is_reported(self):
        self.state["fault"] = "revert"
        rc, info, mut = self.run_cycle()
        self.assertNotEqual(rc, 0, info)
        self.assertIn("restoration incomplete", info)
        self.assertIn("Unexpected pending UCI", info)
        self.assertEqual(mut.count("reload\n"), 2)

    def test_module_reload_and_restore_both_fail(self):
        self.state["fault"] = "modprobe"
        rc, info, mut = self.run_cycle()
        self.assertNotEqual(rc, 0, info)
        self.assertIn("restoration incomplete", info)
        self.assertEqual(mut.count("modprobe\n"), 2)


if __name__ == "__main__":
    unittest.main()
