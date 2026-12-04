#!/usr/bin/env python3
"""Host fixtures: only synthetic mounts, pstore, RAM rings and flash writes."""

import fcntl
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "openwrt-overlay/target/linux/realtek/rtl960x/base-files"
RING_LIMIT = 96
ROOT_MOUNT = "overlayfs:/overlay / overlay rw,upperdir=/overlay/upper 0 0\n"
UBI_MOUNT = "/dev/ubi0_1 /overlay ubifs rw 0 0\n"
PSTORE_MOUNT = "pstore /sys/fs/pstore pstore rw 0 0\n"


class Logging(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="r15-logger-fixtures-")
        self.addCleanup(temp.cleanup)
        self.base = base = Path(temp.name)
        self.bin = base / "bin"
        self.bin.mkdir()
        self.ram = base / "ram"
        self.flash = base / "flash"
        self.pstore = base / "pstore"
        self.pstore.mkdir()
        self.ubi = base / "ubi"
        (self.ubi / "ubi0_1").mkdir(parents=True)
        (self.ubi / "ubi0_1/name").write_text("rootfs_data\n")
        self.mounts = base / "mounts"
        self.mounts.write_text(ROOT_MOUNT + UBI_MOUNT + PSTORE_MOUNT)
        self.input = base / "input"
        self.input.write_text("")
        self.collect = base / "logread.pid"
        self.env = dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin",
                        FIX_INPUT=str(self.input), FIX_COLLECT=str(self.collect))
        common = (BASE / "lib/r15-log-common.sh").read_text()
        for setting, value in dict(R15_RAM=self.ram, R15_FLASH=self.flash, R15_MOUNTS=self.mounts,
                                   R15_UBI=self.ubi, R15_PSTORE=self.pstore).items():
            common = common.replace(next(x for x in common.splitlines()
                                         if x.startswith(setting + "=")), f"{setting}={shlex.quote(str(value))}")
        common = common.replace("'0:700'", shlex.quote(f"{os.getuid()}:700"))
        self.common = base / "common"
        self.common.write_text(common)
        self.logger = base / "logger"
        self.logger.write_text((BASE / "usr/sbin/r15-logger").read_text().replace(
            ". /lib/r15-log-common.sh", f". {shlex.quote(str(self.common))}").replace(
            "MAX_BYTES=262144", f"MAX_BYTES={RING_LIMIT}"))
        self.crash = base / "crashlog"
        self.crash.write_text("extra_command() { :; }; board_name() { echo dlink,r15-a1; }\n" +
                              (BASE / "etc/init.d/r15-crashlog").read_text().replace(
                                  ". /lib/r15-log-common.sh", f". {shlex.quote(str(self.common))}") +
                              '\n"$@"\n')
        self.stub("stat", f"printf '%s\\n' {os.getuid()}:700")
        self.stub("sha256sum", f"exec {shlex.quote(sys.executable)} -c " + shlex.quote(
            "import hashlib, pathlib, sys; p = pathlib.Path(sys.argv[1]); "
            "print(hashlib.sha256(p.read_bytes()).hexdigest(), '', p.name)") + ' "$@"')
        self.stub("cmp", 'test "${FAIL_COPY_COMPARE:-0}" = 0 && exec /usr/bin/cmp "$@"')
        self.stub("sync", 'test "${FAIL_SYNC:-0}" = 0')
        self.stub("df", """printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n'
printf 'fixture 99999 0 %s 0%% /overlay\n' "${FREE_KB:-8000}"
""")
        self.stub("dmesg", 'test "${FAIL_DMESG:-0}" = 0 && echo boot-kernel-record')
        self.stub("logger", 'echo "$*"')
        self.stub("mount", 'exit 1')
        self.stub("mv", """case "$*" in
*"current.log"*) [ "${FAIL_ROTATE:-0}" = 0 ] || exit 1 ;;
esac
exec /bin/mv "$@"
""")
        self.stub("rm", """case "$*" in
*"crash-"*|*"crit-"*) [ "${FAIL_PRUNE:-0}" = 0 ] || exit 1 ;;
esac
exec /bin/rm "$@"
""")
        self.stub("cat", """case "$*" in
/proc/cmdline) echo 'fixture boot arguments';;
'/proc/meminfo /proc/interrupts') printf 'fixture memory and interrupts\n';;
*) exec /bin/cat "$@";;
esac
""")
        self.stub("logread", """if [ "${1:-}" = -f ]; then
	printf '%s\n' "$$" > "$FIX_COLLECT"
	if [ "${WAIT_COLLECT:-0}" = 1 ]; then exec sleep 30; fi
	cat "$FIX_INPUT"
	exit "${LOGREAD_RC:-0}"
fi
test "${LOGREAD_RC:-0}" = 0 && echo fixture-logread
""")
        # macOS doesn't ship util-linux flock. Apply a real kernel lock on the
        # inherited open file description, matching flock's descriptor mode.
        p = self.bin / "flock"
        p.write_text(f"#!{sys.executable}\n" + """import fcntl, sys, time
fd = int(sys.argv[-1])
end = time.monotonic() + (0 if '-n' in sys.argv else 2)
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        sys.exit(0)
    except BlockingIOError:
        if time.monotonic() >= end:
            sys.exit(1)
        time.sleep(.01)
""")
        p.chmod(0o700)

    def stub(self, name, script):
        p = self.bin / name
        p.write_text("#!/bin/sh\n" + script + "\n")
        p.chmod(0o700)

    def r15(self, prog, arg, **kwargs):
        return subprocess.run(["sh", str(prog), arg], env=self.env | kwargs,
                              text=True, capture_output=True, timeout=8)

    def crash_data(self):
        p = self.pstore / "dmesg-ramoops-0"
        p.write_text("Kernel panic: test only\n")
        return p

    def test_mount_must_be_real_rw_retained_overlay(self):
        for mounts in (UBI_MOUNT + PSTORE_MOUNT,
                       ROOT_MOUNT + UBI_MOUNT.replace("ubifs rw", "ubifs ro") + PSTORE_MOUNT,
                       ROOT_MOUNT.replace("/overlay/upper", "/tmp/root/upper") + UBI_MOUNT + PSTORE_MOUNT,
                       ROOT_MOUNT + UBI_MOUNT + PSTORE_MOUNT + "tmpfs /etc/crashlogs tmpfs rw 0 0\n"):
            self.mounts.write_text(mounts)
            result = self.r15(self.crash, "save")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("UBIFS", result.stderr)
            self.assertFalse(self.flash.exists())

    def test_wrong_ubi_volume_is_not_persistent_evidence(self):
        (self.ubi / "ubi0_1/name").write_text("other\n")
        self.assertNotEqual(self.r15(self.crash, "save").returncode, 0)
        self.assertFalse(self.flash.exists())

    def test_pstore_not_assumed_from_directory(self):
        self.mounts.write_text(ROOT_MOUNT + UBI_MOUNT +
                               PSTORE_MOUNT.replace("pstore rw", "tmpfs rw"))
        p = self.crash_data()
        result = self.r15(self.crash, "start")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verified pstore", result.stderr)
        self.assertTrue(p.exists())
        self.assertFalse(self.flash.exists())

    def test_archive_stable_records_and_deduplicate_warm_boot(self):
        p = self.crash_data()
        result = self.r15(self.crash, "start", LOGREAD_RC="4")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest, = self.flash.glob("crash-*")
        self.assertEqual((dest / p.name).read_bytes(), p.read_bytes())
        self.assertIn("logread_status=unavailable", (dest / "meta.txt").read_text())
        self.assertFalse((dest / "logread.txt").exists())
        self.assertEqual(self.r15(self.crash, "start").stdout, "")
        self.assertEqual(list(self.flash.glob("crash-*")), [dest])

    def test_clean_boot_does_not_write_flash(self):
        (self.pstore / "console-ramoops-0").write_text("normal boot\n")
        self.assertEqual(self.r15(self.crash, "start").returncode, 0)
        self.assertFalse(self.flash.exists())

    def test_snapshot_failures_retain_pstore_and_remove_staging(self):
        p = self.crash_data()
        for env in ({"FAIL_DMESG": "1"}, {"FAIL_SYNC": "1"},
                    {"FAIL_COPY_COMPARE": "1"}, {"FREE_KB": "4096"}):
            result = self.r15(self.crash, "start", **env)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertTrue(p.exists())
            self.assertFalse(list(self.flash.glob("crash-*")))
            self.assertFalse(list(self.flash.glob(".r15-stage.*")))

    def test_prune_failure_does_not_claim_success_or_repeat_archive(self):
        self.flash.mkdir(mode=0o700)
        for i in range(8):
            (self.flash / f"crash-old{i}").mkdir()
        p = self.crash_data()
        for _ in range(2):
            result = self.r15(self.crash, "start", FAIL_PRUNE="1")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("retention", result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertTrue(p.exists())
            self.assertEqual(len(list(self.flash.glob("crash-*"))), 9)

    def test_ram_ring_hard_bounds_and_logread_exit_visible(self):
        self.input.write_text("A" * 40 + "\n" + "B" * 80 + "\n" + "C" * 300 + "\n")
        result = self.r15(self.logger, "daemon", LOGREAD_RC="23")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("logread stopped (exit 23)", result.stderr)
        self.assertEqual((self.ram / "prev.2.log").read_text(), "A" * 40 + "\n")
        self.assertEqual((self.ram / "prev.1.log").read_text(), "B" * 80 + "\n")
        current = (self.ram / "current.log").read_bytes()
        self.assertEqual(len(current), RING_LIMIT)
        self.assertTrue(current.endswith(b" [truncated]\n"))
        self.assertFalse(list(self.ram.glob(".reader.*")))

    def test_rotation_failure_does_not_truncate_current(self):
        self.assertEqual(self.r15(self.logger, "rotate").returncode, 0)
        current = self.ram / "current.log"
        current.write_text("preserve me\n")
        failed = self.r15(self.logger, "rotate", FAIL_ROTATE="1")
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(current.read_text(), "preserve me\n")

    def test_lock_contention_never_steals_a_lock(self):
        self.assertEqual(self.r15(self.logger, "rotate").returncode, 0)
        current = self.ram / "current.log"
        current.write_text("preserve me\n")
        with (self.ram / ".ring.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            refused = self.r15(self.logger, "rotate")
            self.assertIn("lock unavailable", refused.stderr)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(current.read_text(), "preserve me\n")
        self.assertEqual(self.r15(self.logger, "rotate").returncode, 0)
        self.assertFalse(current.exists())
        self.assertEqual((self.ram / "prev.1.log").read_text(), "preserve me\n")

    def test_collector_terminates_child_and_drops_lifetime_lock(self):
        daemon = subprocess.Popen(["sh", str(self.logger), "daemon"],
                                  env=self.env | {"WAIT_COLLECT": "1"},
                                  text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 3
            while not self.collect.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            child = int(self.collect.read_text())
            refusal = self.r15(self.logger, "daemon")
            self.assertIn("another RAM collector", refusal.stderr)
            daemon.send_signal(signal.SIGTERM)
            _, err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, err)
            with self.assertRaises(ProcessLookupError):
                os.kill(child, 0)
            self.assertFalse(list(self.ram.glob(".reader.*")))
        finally:
            if daemon.poll() is None:
                os.kill(daemon.pid, signal.SIGKILL)
                daemon.communicate(timeout=5)

    def test_critical_snapshot_requires_ring_records_and_other_evidence(self):
        empty = self.r15(self.logger, "critdump")
        self.assertNotEqual(empty.returncode, 0)
        self.assertIn("RAM ring has no records", empty.stderr)
        self.assertFalse(list(self.flash.glob("crit-*")))
        self.assertFalse(list(self.flash.glob(".r15-stage.*")))
        (self.ram / "current.log").write_text("fixture log record\n")
        self.assertNotEqual(self.r15(self.logger, "critdump", FAIL_DMESG="1").returncode, 0)
        success = self.r15(self.logger, "critdump")
        self.assertEqual(success.returncode, 0, success.stderr)
        dest = Path(success.stdout.strip())
        self.assertEqual({p.name for p in dest.iterdir()},
                         {"meta.txt", "dmesg.txt", "ram-ring-tail.txt", "state.txt"})

    def test_firstboot_does_not_override_site_uci(self):
        for file in ("96_r15-crashlog", "97_r15-logger"):
            self.assertFalse((BASE / "etc/uci-defaults" / file).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
