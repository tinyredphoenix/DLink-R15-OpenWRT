#!/usr/bin/env python3
"""Test target sampling and the independent journal checker using host fixtures."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest

AUTOMATION = Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft/automation"
BOOT = "12345678-1234-1234-1234-123456789abc"
OTHER_BOOT = "fedcba98-1234-1234-1234-123456789abc"

STUB = r'''
import os
from pathlib import Path
import sys

cmd = Path(sys.argv[0]).name
a = sys.argv[1:]
root = Path(os.environ["FIXTURE"])
fault = os.environ.get("FAULT", "")
proc = root / "proc"
if cmd == "id":
    print(0)
elif cmd == "uci":
    if a[0] == "-X":
        print("wireless.radio_a=wifi-device\nwireless.radio_b=wifi-device")
    else:
        _, radio, opt = a[-1].split(".")
        band = "2g" if radio == "radio_a" else "5g"
        device = "0000" if radio == "radio_a" else "0001"
        optval = {"type": "mac80211", "band": band, "path": f"soc/pci{device}:00/{device}:00:00.0"}
        if opt not in optval:
            sys.exit(1)
        print(optval[opt])
elif cmd == "sleep":
    clock = proc / "uptime"
    second = int(clock.read_text().split(".")[0]) + int(a[0])
    if fault == "missed_sample":
        second += 3
    clock.write_text(f"{second}.00 99.99\n")
    if fault == "changed_boot":
        (proc / "sys/kernel/random/boot_id").write_text("fedcba98-1234-1234-1234-123456789abc\n")
    if fault == "changed_mount":
        mounts = proc / "self/mountinfo"
        mounts.write_text(mounts.read_text().replace("25 22 0:102", "99 22 0:103"))
    if fault == "aer":
        p, = (root / "sys/devices").glob("**/0001:00:00.0/aer_dev_correctable")
        p.write_text("Receiver Error 1\nTOTAL_ERR_COR 1\n")
    for direction in ("rx", "tx"):
        stat = root / f"sys/class/net/eth0/statistics/{direction}_bytes"
        val = int(stat.read_text())
        step = 0 if fault == "no_load" and direction == "tx" else 1024
        stat.write_text(f"{val + step}\n")
elif cmd == "logread":
    print("Fixture log only")
elif cmd == "ethtool":
    if fault == "ethernet":
        sys.exit(1)
    print("fixture_phy_errors: 0")
elif cmd == "iw":
    if a == ["dev"]:
        print("phy#0\n\tInterface wlan0")
    elif fault == "station":
        sys.exit(1)
elif cmd == "timeout":
    os.execvp(a[3], a[3:])
elif cmd == "df":
    print("Filesystem 1024-blocks Used Available Capacity Mounted on")
    avail = 1000 if fault == "full" else 65536
    print(f"fixture share 131072 0 {avail} 0% .")
else:
    sys.exit(125)
'''


class Soak(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.sys = self.root / "sys"
        self.proc = self.root / "proc"
        self.tempfs = self.root / "tmpfs"
        self.tempfs.mkdir()
        self.netfs = self.root / "mnt" / "nfs"
        self.netfs.mkdir(parents=True)
        self.out = self.tempfs / "run"
        self.manifest = self.out / "manifest.txt"
        tools = self.root / "bin"
        tools.mkdir()
        cmd = tools / "stub"
        cmd.write_text("#!/usr/bin/env python3\n" + STUB)
        cmd.chmod(0o755)
        for name in ("id", "uci", "sleep", "logread", "ethtool", "iw", "timeout", "df"):
            (tools / name).symlink_to(cmd)
        self.put(self.root / "board", "dlink,r15-a1")
        self.put(self.proc / "sys/kernel/random/boot_id", BOOT)
        self.put(self.proc / "uptime", "100.00 0.00")
        for name in ("meminfo", "vmstat", "interrupts", "stat"):
            self.put(self.proc / name, "fixture")
        self.mountinfo = self.proc / "self/mountinfo"
        self.put(self.mountinfo, f"22 11 0:101 / / rw - overlay overlay rw\n"
                 f"25 22 0:102 / {self.tempfs} rw - tmpfs tmpfs rw\n"
                 f"26 22 0:104 / {self.netfs} rw - nfs4 fixture:/data rw")
        self.pci("0000", "0x818c", "rtl8192fe", "phy0")
        self.pci("0001", "0x8852", "rtw89_8852ae", "phy1")
        self.put(self.sys / "kernel/debug/ieee80211/phy0/rtl8192fe/cal", "cal_loaded: 1 lck_ok: 1")
        self.put(self.sys / "kernel/debug/ieee80211/phy0/rtl8192fe/stats", "fixture")
        for direction in ("rx", "tx"):
            self.put(self.sys / f"class/net/eth0/statistics/{direction}_bytes", "0")
        real_script = (AUTOMATION / "g8-soak-sampler.sh").read_text()
        for var, val in {
            "script_dir": AUTOMATION, "sys": self.sys, "proc": self.proc, "board": self.root / "board",
            "tmp_mount": self.tempfs, "net_mount": self.netfs.parent,
        }.items():
            line = next(line for line in real_script.splitlines() if line.startswith(var + "="))
            real_script = real_script.replace(line + "\n", f"{var}={shlex.quote(str(val))}\n", 1)
        self.script = self.root / "sampler"
        self.script.write_text(real_script)
        self.env = {
            "OUT_DIR": str(self.out), "DURATION_SECONDS": "11", "INTERVAL_SECONDS": "5",
            "MAX_LAG_SECONDS": "2", "MAX_SAMPLES": "2", "FIXTURE": str(self.root),
            "PATH": str(tools) + os.pathsep + os.environ["PATH"],
        }

    @staticmethod
    def put(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n")

    def pci(self, domain, device, driver, phy):
        bdf = f"{domain}:00:00.0"
        pci = self.sys / f"devices/platform/soc/pci{domain}:00/{bdf}"
        d = pci / "ieee80211" / phy
        d.mkdir(parents=True)
        (d / "device").symlink_to(pci)
        driverdir = self.sys / "bus/pci/drivers" / driver
        driverdir.mkdir(parents=True)
        (pci / "driver").symlink_to(driverdir)
        entry = self.sys / "bus/pci/devices" / bdf
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.symlink_to(pci)
        self.put(pci / "vendor", "0x10ec")
        self.put(pci / "device", device)
        for name, label in (("fatal", "FATAL"), ("nonfatal", "NONFATAL"), ("correctable", "COR")):
            self.put(pci / f"aer_dev_{name}", f"Receiver Error 0\nTOTAL_ERR_{label} 0")

    def collect(self, **override):
        return subprocess.run(
            ["sh", self.script], env=self.env | override,
            capture_output=True, text=True, timeout=20,
        )

    def verify(self, *flags):
        return subprocess.run(
            [sys.executable, AUTOMATION / "r15-soak-verify.py", self.manifest, *flags],
            capture_output=True, text=True, timeout=10,
        )

    def test_idle_retention_and_short_final_period(self):
        ser = self.sys / "kernel/debug/ieee80211/phy1/rtw89/ser_counters"
        ser.parent.mkdir(parents=True)
        os.mkfifo(ser)  # A mistaken read would block.
        p = self.collect()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(sorted(p.name for p in self.out.glob("sample-*")), ["sample-000002", "sample-000003"])
        self.assertIn(f"sample 3 11 11 11 {BOOT}", self.manifest.read_text())
        host = self.verify()
        self.assertEqual(host.returncode, 0, host.stderr)
        self.assertIn("3/3 idle", host.stdout)

    def test_network_mount_and_external_load(self):
        out = self.netfs / "run"
        p = self.collect(OUT_DIR=str(out), SOAK_MODE="loaded", LOAD_IFACE="eth0")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.manifest = out / "manifest.txt"
        self.assertEqual(self.verify().returncode, 0)
        self.assertIn("SER unavailable", (out / "sample-000003/rtw89-ser-status.txt").read_text())

    def test_flash_or_fake_mnt_rejected(self):
        p = self.collect(OUT_DIR=str(self.netfs.parent / "flash-run"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Refusing output", p.stderr)
        self.assertFalse((self.netfs.parent / "flash-run").exists())

    def assert_collector_failed(self, fault, reason, **env):
        result = self.collect(FAULT=fault, **env)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"failed {reason}", self.manifest.read_text())
        self.assertNotIn("sample 1 ", self.manifest.read_text())
        verdict = self.verify()
        self.assertNotEqual(verdict.returncode, 0)
        self.assertIn("router reported", verdict.stderr)

    def test_changed_mount(self):
        self.assert_collector_failed("changed_mount", "boot_or_mount")

    def test_reboot(self):
        self.assert_collector_failed("changed_boot", "boot_or_mount")

    def test_late_sample(self):
        self.assert_collector_failed("missed_sample", "schedule")

    def test_missing_ethernet_statistics(self):
        self.assert_collector_failed("ethernet", "collector")

    def test_station_read_failure(self):
        self.assert_collector_failed("station", "collector")

    def test_low_free_space(self):
        self.assert_collector_failed("full", "boot_or_mount")

    def test_changed_aer(self):
        self.assert_collector_failed("aer", "aer")

    def test_loaded_requires_both_directions(self):
        self.assert_collector_failed("no_load", "load", SOAK_MODE="loaded", LOAD_IFACE="eth0")

    def test_required_ser_absent(self):
        self.assert_collector_failed("", "ser", SOAK_MODE="loaded", LOAD_IFACE="eth0", SOAK_REQUIRE_SER="1")

    def test_external_checker_rejects_corrupt_or_missing_samples(self):
        self.out.mkdir()
        start = f"r15-soak-v1\nstart {BOOT} 100 10 5 2 idle\n"
        good_sample = f"sample 1 5 5 5 {BOOT}\n"
        for result in (
            start + f"sample 2 10 10 11 {BOOT}\ncomplete 2 11 {BOOT}\n",
            start + good_sample + f"sample 2 10 13 13 {BOOT}\ncomplete 2 13 {BOOT}\n",
            start + good_sample + f"sample 2 10 10 11 {OTHER_BOOT}\n",
            start + good_sample,
            start + good_sample + f"sample 2 10 10 11 {BOOT}\ncomplete 2 11 {BOOT}",
            start + good_sample + f"sample 2 10 10 11 {BOOT}\ncomplete 2 11 {BOOT}\npartial",
        ):
            with self.subTest(result=result):
                self.manifest.write_text(result)
                self.assertNotEqual(self.verify().returncode, 0)

    def test_follow_accepts_an_appended_terminal_record(self):
        self.out.mkdir()
        self.manifest.write_text(f"r15-soak-v1\nstart {BOOT} 100 5 5 2 idle\n")
        argv = [sys.executable, AUTOMATION / "r15-soak-verify.py", self.manifest, "--follow", "--poll", "0.1"]
        with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as watcher:
            time.sleep(0.2)
            with self.manifest.open("a") as stream:
                stream.write(f"sample 1 5 5 5 {BOOT}\ncomplete 1 5 {BOOT}\n")
            stdout, stderr = watcher.communicate(timeout=3)
            self.assertEqual(watcher.returncode, 0, stderr)
            self.assertIn("1/1 idle", stdout)

    def test_external_watcher_does_not_accept_last_sample_without_terminal(self):
        self.out.mkdir()
        self.manifest.write_text(f"r15-soak-v1\nstart {BOOT} 100 5 5 2 idle\nsample 1 5 5 7 {BOOT}\n")
        host = self.verify("--follow", "--poll", "0.1")
        self.assertNotEqual(host.returncode, 0)
        self.assertIn("no scheduled heartbeat", host.stderr)

    def test_external_watcher_times_out_without_a_run(self):
        host = self.verify("--follow", "--wait-start", "1", "--poll", "0.1")
        self.assertNotEqual(host.returncode, 0)
        self.assertIn("no scheduled heartbeat", host.stderr)


if __name__ == "__main__":
    unittest.main()
