#!/usr/bin/env python3
"""Real pinned UCI fixtures for FT preparation; no Wi-Fi or service commands."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import shutil
import shlex
import unittest

HERE = Path(__file__).resolve().parent
MODULE = runpy.run_path(str(HERE / "r15-role-ownership.py"))
UCI = MODULE["UCI"]
AUTOMATION = MODULE["AUTOMATION"]
BSSID5 = "02:11:00:00:00:05"
BSSID24 = "02:11:00:00:00:24"
EXTERNAL = "02:11:00:00:00:99"
SHARED_KEY = "0123456789abcdef" * 4
REMOTE_R0 = "23a456789bcdef01" * 4
REMOTE_R1 = "f01234a56789bcde" * 4
PASSPHRASE = "synthetic-test-passphrase"


class Roaming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not UCI:
            raise SystemExit("Set R15_HOST_UCI to a host uci binary")

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="r15-ft-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config"
        self.config.mkdir()
        self.txn = self.root / "txn"
        self.txn.mkdir()
        self.blank = self.root / "blank"
        self.blank.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.automation = self.root / "automation"
        shutil.copytree(AUTOMATION, self.automation)
        network = MODULE["NETWORK"]
        wireless = MODULE["WIRELESS"].replace("option network 'lan'", "option network 'guest'")
        for name, body in dict(network=network, wireless=wireless, firewall=MODULE["FIREWALL"],
                               usteer="config usteer 'main'\n option network 'lan'\n").items():
            (self.config / name).write_text(body)
        wrapper = self.bin / "uci"
        wrapper.write_text(f'''#!/bin/sh
case "$1" in
-c) exec {shlex.quote(UCI)} "$@" ;;
*) exec {shlex.quote(UCI)} -c {shlex.quote(str(self.config))} -C {shlex.quote(str(self.blank))} -t {shlex.quote(str(self.blank))} "$@" ;;
esac
''')
        wrapper.chmod(0o755)
        self.env = os.environ | {"PATH": f"{self.bin}:{os.environ['PATH']}"}
        base = (self.automation / "apply-role-profile.sh").read_text().split('\ncase "${1:-}" in\n', 1)[0]
        base = base.replace("config_dir=/etc/config", f"config_dir={shlex.quote(str(self.config))}")
        assert "select_config_set()" in base and "prepare()" in base
        self.command = self.automation / "fixture.sh"
        self.command.write_text(base + '''
select_config_set usteer-roaming
txn=$1
profile_file=$2
. "$script_dir/roaming-profile.sh"
prepare_ft
''')
        self.profile = self.root / "private.uci"
        s = (self.automation / "usteer-roaming.uci").read_text()
        for word, value in {
            "SHARED_PASSPHRASE": PASSPHRASE, "AX6000_BSSID": EXTERNAL,
            "AX6000_NASID": "AX-BSS", "AX6000_R1KH_ID": EXTERNAL,
            "R0KH_KEY": REMOTE_R0, "R1KH_KEY": REMOTE_R1,
            "R15_2G_BSSID": BSSID24, "R15_2G_R1KH_ID": BSSID24,
            "R15_5G_BSSID": BSSID5, "R15_5G_R1KH_ID": BSSID5, "LOCAL_PAIR_KEY": SHARED_KEY,
        }.items():
            s = s.replace(f"REPLACE_WITH_{word}", value)
        assert "REPLACE_WITH_" not in s
        self.profile.write_text(s)

    def edit(self, old, new):
        s = self.profile.read_text()
        self.assertIn(old, s)
        self.profile.write_text(s.replace(old, new, 1))

    def prepare(self, rejects=None):
        before = {p.name: p.read_bytes() for p in self.config.iterdir()}
        r = subprocess.run(["sh", self.command, self.txn, self.profile], env=self.env,
                           capture_output=True, text=True, timeout=12)
        self.assertEqual({p.name: p.read_bytes() for p in self.config.iterdir()}, before)
        self.assertNotIn(PASSPHRASE, r.stdout + r.stderr)
        self.assertNotIn(SHARED_KEY, r.stdout + r.stderr)
        self.assertEqual(list(self.txn.glob("roam*.r?")), [])
        if rejects is None:
            self.assertEqual(r.returncode, 0, (r.stderr, r.stdout))
        else:
            self.assertNotEqual(r.returncode, 0, r)
            self.assertIn(rejects, r.stderr)

    def test_good_ft_pair_preserves_lan_firewall_and_other_network_aps(self):
        self.prepare()
        for pkg in ("network", "firewall"):
            self.assertEqual((self.txn / "staged" / pkg).read_bytes(),
                             (self.config / pkg).read_bytes())
        wireless = (self.txn / "staged/wireless").read_text()
        for token in ("roam5", "roam24", "r5", "r24", "private-example", "guest"):
            self.assertIn(token, wireless)

    def test_reject_different_ssid(self):
        self.edit("roam24.ssid='R15-ROAM'", "roam24.ssid='wrong'")
        self.prepare("disagree on ssid")

    def test_reject_wildcard_even_with_nonplaceholder_key(self):
        self.edit(f"r0kh='{EXTERNAL}", "r0kh='ff:ff:ff:ff:ff:ff")
        self.prepare("valid peer tables")

    def test_reject_wrong_reciprocal_local_secret(self):
        self.edit(f"{BSSID24} R15-2G {SHARED_KEY}", f"{BSSID24} R15-2G {REMOTE_R0}")
        self.prepare("reciprocal")

    def test_reject_duplicate_local_bssid(self):
        self.edit(f"roam24.macaddr='{BSSID24}'", f"roam24.macaddr='{BSSID5}'")
        self.prepare("valid peer tables")  # self peer is already invalid before uniqueness check

    def test_reject_bad_keylength(self):
        self.edit(SHARED_KEY, SHARED_KEY[:31])
        self.prepare("valid peer tables")

    def test_reject_undeclared_option_even_when_uci_would_accept_it(self):
        self.edit("set usteer.main='usteer'", "set usteer.main='usteer'\nset wireless.roam5.sae_pwe='2'")
        self.prepare("unexpected option")

    def test_reject_existing_active_lan_ap_instead_of_deleting_it(self):
        p = self.config / "wireless"
        p.write_text(MODULE["WIRELESS"])
        self.prepare("existing LAN AP")

    def test_dry_run_redacts_passphrase_and_key_holder_secrets(self):
        script = self.automation / "apply-usteer-roaming.sh"
        r = subprocess.run(["sh", script, "--dry-run", "--profile-file", self.profile],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(PASSPHRASE, r.stdout)
        for v in (SHARED_KEY, REMOTE_R0, REMOTE_R1):
            self.assertNotIn(v, r.stdout)
        self.assertIn("<REDACTED>", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
