#!/usr/bin/env python3
"""Host fixtures for the production IRQ affinity service and status command."""
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

SOURCE = (Path(__file__).resolve().parents[1] /
          "openwrt-overlay/target/linux/realtek/rtl960x/base-files/etc/init.d/r15-irq-affinity")
BOOT_ROWS = (
    " 23:          5       0       0       0  MIPS GIC  14  Level   eth0",
    " 49:          0       3       0        0  MIPS GIC  49  Level   rtw89_pci",
    " 50:          0       0       3        0  MIPS GIC  50  Level   rtl8192fe",
)
AVAILABLE = {23: 1, 49: 2, 50: 3}


class Affinity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.proc = root / "proc"
        self.proc.mkdir()
        self.sys = root / "online"
        self.lock = root / "affinity.lock"
        self.sys.write_text("0-3\n")
        self.set_irq_rows(*BOOT_ROWS)
        for irq, desired in AVAILABLE.items():
            entry = self.proc / "irq" / str(irq)
            entry.mkdir(parents=True)
            (entry / "smp_affinity_list").write_text("0-3\n")
            (entry / "effective_affinity_list").write_text(f"{desired}\n")
        source = SOURCE.read_text()
        for var, dest in {"proc_dir": self.proc, "online_file": self.sys, "lock_file": self.lock}.items():
            line = next(line for line in source.splitlines() if line.startswith(var + "="))
            source = source.replace(line + "\n", f"{var}={shlex.quote(str(dest))}\n", 1)
        self.script = root / "service"
        self.script.write_text(source)

    def set_irq_rows(self, *rows):
        (self.proc / "interrupts").write_text(" CPU0 CPU1 CPU2 CPU3\n" + "\n".join(rows) + "\n")

    def call(self, action="start", hooks="", board="dlink,r15-a1"):
        command = """
            extra_command() { :; }
            test_board=$2
            board_name() { printf '%s\\n' "$test_board"; }
            logger() { shift 2; printf '%s\\n' "$*"; }
            flock() { [ "$1" = "9" ]; }
            sleep() { :; }
            . "$1"
        """
        return subprocess.run(
            ["sh", "-c", command + "\n" + hooks + "\n" + action,
             "fixture", self.script, board],
            capture_output=True, text=True, timeout=5,
        )

    def requests(self):
        return {n: (self.proc / "irq" / str(n) / "smp_affinity_list").read_text().strip()
                for n in AVAILABLE}

    def test_all_assignments_verified(self):
        p = self.call()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.requests(), {n: str(v) for n, v in AVAILABLE.items()})
        self.assertEqual(p.stdout.count("requested/effective"), 3)
        self.assertEqual(self.call("status").returncode, 0)

    def test_status_does_not_mutate(self):
        before = self.requests()
        p = self.call("status")
        self.assertEqual(p.returncode, 1)
        self.assertFalse(self.lock.exists())
        self.assertEqual(before, self.requests())
        self.assertIn("expected CPU", p.stdout)

    def test_on_other_models_do_nothing(self):
        before = self.requests()
        p = self.call(board="not-r15")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")
        self.assertFalse(self.lock.exists())
        self.assertEqual(before, self.requests())

    def test_partial_irq_discovery_is_not_success(self):
        self.set_irq_rows(*BOOT_ROWS[:2], BOOT_ROWS[2] + "_missing")
        p = self.call()
        self.assertEqual(p.returncode, 3)
        self.assertIn("rtl8192fe: IRQ not present yet", p.stdout)
        self.assertEqual(self.requests(), {23: "1", 49: "2", 50: "0-3"})

    def test_ambiguous_action_not_first_match(self):
        self.set_irq_rows(*BOOT_ROWS, BOOT_ROWS[0].replace("23:", "28:"))
        p = self.call()
        self.assertEqual(p.returncode, 1)
        self.assertIn("eth0: ambiguous", p.stdout)
        self.assertEqual(self.requests(), {23: "0-3", 49: "2", 50: "3"})

    def test_failed_first_write_not_hidden_by_other_successes(self):
        hooks = """request_cpu() {
            [ "$1" != "23" ] || return 1
            printf '%s\\n' "$2" >"$proc_dir/irq/$1/smp_affinity_list"
        }"""
        p = self.call(hooks=hooks)
        self.assertEqual(p.returncode, 1)
        self.assertIn("eth0 IRQ 23: failed to request CPU 1", p.stdout)
        self.assertIn("rtl8192fe IRQ 50 requested/effective CPU 3", p.stdout)

    def test_shared_line_keeps_confirmed_request(self):
        self.set_irq_rows(BOOT_ROWS[0] + ", rtw89_pci", BOOT_ROWS[2])
        p = self.call()
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.requests()[23], "1")
        self.assertIn("shares line; keeping CPU 1 rather than 2", p.stdout)

    def test_shared_line_retries_if_first_request_failed(self):
        self.set_irq_rows(BOOT_ROWS[0] + ", rtw89_pci", BOOT_ROWS[2])
        hooks = """request_cpu() {
            [ "$2" != "1" ] || return 1
            printf '%s\\n' "$2" >"$proc_dir/irq/$1/smp_affinity_list"
            printf '%s\\n' "$2" >"$proc_dir/irq/$1/effective_affinity_list"
        }"""
        p = self.call(hooks=hooks)
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertEqual(self.requests()[23], "2")
        self.assertIn("rtw89_pci IRQ 23 requested/effective CPU 2", p.stdout)
        self.assertNotIn("shares line", p.stdout)

    def test_effective_missing_not_counted_as_applied(self):
        eff = self.proc / "irq/23/effective_affinity_list"
        eff.unlink()
        p = self.call()
        self.assertEqual(p.returncode, 3)
        self.assertIn("effective affinity unavailable", p.stdout)
        self.assertEqual(self.requests()[23], "1")

    def test_effective_mismatch_fails_after_retry(self):
        (self.proc / "irq/23/effective_affinity_list").write_text("0\n")
        p = self.call()
        self.assertEqual(p.returncode, 1)
        self.assertIn("effective CPU list 0: mismatch", p.stdout)

    def test_request_without_matching_readback_fails(self):
        p = self.call(hooks="request_cpu() { return 0; }")
        self.assertEqual(p.returncode, 1)
        self.assertIn("did not read back", p.stdout)

    def test_present_but_offline_cpu(self):
        self.sys.write_text("0-1,3\n")
        p = self.call()
        self.assertEqual(p.returncode, 3)
        self.assertIn("target CPU 2 is offline", p.stdout)
        self.assertEqual(self.requests(), {23: "1", 49: "0-3", 50: "3"})


    def test_failure_outranks_an_absent_irq(self):
        self.set_irq_rows(*BOOT_ROWS[:2])
        p = self.call(hooks="request_cpu() { return 1; }")
        self.assertEqual(p.returncode, 1)
        self.assertIn("failed to request", p.stdout)
        self.assertIn("IRQ not present yet", p.stdout)

    def invoke_hook(self, path, action, result):
        source = (SOURCE.parents[1] / path).read_text()
        self.assertEqual(source.count(". /lib/functions.sh"), 1)
        source = source.replace(". /lib/functions.sh", "board_name() { echo dlink,r15-a1; }")
        fake = self.script.parent / "fake-init"
        fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$1"\n[ "$1" = enable ] || exit {result}\n')
        fake.chmod(0o755)
        source = source.replace("/etc/init.d/r15-irq-affinity", shlex.quote(str(fake)))
        return subprocess.run(["sh", "-c", f"ACTION={shlex.quote(action)}\n" + source],
                              capture_output=True, text=True, timeout=5)

    def test_late_ifup_retries_but_mismatch_is_visible(self):
        path = "hotplug.d/net/99-r15-irq-affinity"
        for status, expected in ((0, 0), (3, 0), (1, 1)):
            with self.subTest(status=status):
                p = self.invoke_hook(path, "ifup", status)
                self.assertEqual(p.returncode, expected, p.stderr)
                self.assertEqual(p.stdout, "start\n")
        self.assertEqual(self.invoke_hook(path, "remove", 1).stdout, "")

    def test_uci_defaults_accepts_pending_not_failure(self):
        path = "uci-defaults/95_r15-irq-affinity"
        pending = self.invoke_hook(path, "", 3)
        self.assertEqual(pending.returncode, 0)
        self.assertEqual(pending.stdout, "enable\nstart\n")
        self.assertEqual(self.invoke_hook(path, "", 1).returncode, 1)


if __name__ == "__main__":
    unittest.main()
