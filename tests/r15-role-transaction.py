#!/usr/bin/env python3
"""Exercise role transactions with temporary config and injected host stubs."""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time

AUTOMATION = pathlib.Path(__file__).resolve().parents[1] / "openwrt-overlay/g6-draft/automation"
CONFIGS = ("network", "wireless", "dhcp", "firewall", "usteer")
MOCK = r'''#!/usr/bin/env python3
import fcntl
import os
import pathlib
import sys
import time
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
root = pathlib.Path(os.environ["R15_FIXTURE"])
if name == "flock":
    try:
        fcntl.flock(int(args[-1]), fcntl.LOCK_EX | (fcntl.LOCK_NB if "-n" in args else 0))
    except BlockingIOError:
        sys.exit(1)
elif name == "setsid":
    os.setsid()
    os.execv(args[0], args)
elif name == "id":
    print("0")
elif name == "stat":
    print("0:600")
elif name == "usteer":
    sys.exit(1 if (root / "usteer-off").exists() else 0)
elif name == "sleep":
    if args[0] == "1":
        time.sleep(0.03)
    else:
        for attempt in range(200):
            if (root / "expire").exists():
                break
            time.sleep(0.03)
        else:
            sys.exit(1)
elif name == "timeout":
    with (root / "service-log").open("a") as log:
        print(" ".join(args[3:]), file=log)
    if args[3] == "wifi" and (root / "fail-once").exists():
        (root / "fail-once").unlink()
        sys.exit(1)
elif name == "uci":
    if args == ["changes"]:
        if (root / "pending").exists():
            print("pending simulated changes")
        sys.exit(0)
    assert args[:1] == ["-c"], args
    stage = pathlib.Path(args[1])
    assert stage.is_relative_to(root / "state") and stage.name == "staged"
    cmd = args[6:]
    if "-X" in cmd:
        print("network.cfg0100=device\nnetwork.cfg0100.name='br-lan'\nnetwork.cfg0100.type='bridge'")
    elif cmd[:2] == ["-q", "get"]:
        if cmd[2] == "network.cfg0100":
            print("device")
        elif cmd[2] == "network.cfg0100.type":
            print("bridge")
        else:
            sys.exit(1)
    elif cmd == ["batch"]:
        assert "set network.wan.proto='dhcp'" in sys.stdin.read()
        if (root / "batch-error").exists():
            print("simulated uci command error (exit still zero)", file=sys.stderr)
        (stage / "network").write_text("new role\n")
else:
    raise AssertionError(name)
'''


class Scenario:
    def __init__(self, root):
        self.root = root
        self.state = root / "state"
        self.config = root / "config"
        mocks = root / "bin"
        work = root / "automation"
        self.config.mkdir()
        mocks.mkdir()
        work.mkdir()
        for cfg in CONFIGS:
            (self.config / cfg).write_text(f"original {cfg}\n")
        (root / "uptime").write_text("100.00 0.00\n")
        mock = mocks / "stub"
        mock.write_text(MOCK)
        mock.chmod(0o755)
        for cmd in ("flock", "setsid", "id", "sleep", "timeout", "uci", "usteer", "stat"):
            (mocks / cmd).symlink_to(mock)
        self.script = work / "apply-role-profile.sh"
        code = (AUTOMATION / self.script.name).read_text()
        for old, new in {
            "state_dir=/var/run/r15-role": f"state_dir='{self.state}'",
            "config_dir=/etc/config": f"config_dir='{self.config}'",
            "/etc/init.d/usteer enabled": "usteer enabled",
            "/etc/init.d/usteer running": "usteer running",
            "</proc/uptime": f"<'{root / 'uptime'}'",
        }.items():
            assert code.count(old) == 1
            code = code.replace(old, new)
        self.script.write_text(code)
        shutil.copytree(AUTOMATION / "profiles", work / "profiles")
        shutil.copyfile(AUTOMATION / "render-bridge-profile.sh", work / "render-bridge-profile.sh")
        # This fixture injects I/O failures in the transaction coordinator.
        # The real prepare/ownership code separately runs with pinned host UCI.
        (work / "role-ownership.sh").write_text(
            "role_preflight() { :; }\nrole_validate() { :; }\n"
        )
        (work / "roaming-profile.sh").write_text("""
prepare_ft() {
    mkdir "$txn/original" "$txn/staged"
    for cfg in $config_inputs; do cp "$config_dir/$cfg" "$txn/original/$cfg"; done
    for cfg in $configs; do printf 'new FT %s\n' "$cfg" > "$txn/staged/$cfg"; done
}
""")
        self.private = root / "private.uci"
        self.private.write_text("# harmless FT transaction fixture\n")
        self.private.chmod(0o600)
        self.env = dict(os.environ, PATH=f"{mocks}:{os.environ['PATH']}", R15_FIXTURE=str(root))

    def cli(self, *args, code=0):
        r = subprocess.run(
            ["sh", str(self.script), *args], capture_output=True, text=True, env=self.env, timeout=8
        )
        assert r.returncode == code, (r.args, r.returncode, r.stdout, r.stderr)
        return r.stdout + r.stderr

    def apply(self):
        result = self.cli("router-dhcp-ipv6", "--apply", "--rollback-timeout", "60")
        return re.search(r"Transaction: (txn\.[a-zA-Z0-9]+)", result).group(1)

    def wait(self, txn, phase):
        folder = self.state / txn
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if (folder / "phase").read_text().strip() == phase:
                return
            time.sleep(0.03)
        raise AssertionError((txn, phase, (folder / "phase").read_text(), (folder / "log").read_text()))

    def expire(self):
        (self.root / "uptime").write_text("161.00 0.00\n")
        (self.root / "expire").touch()

    def check_original(self):
        for cfg in CONFIGS:
            assert (self.config / cfg).read_text() == f"original {cfg}\n"


def main():
    with tempfile.TemporaryDirectory(prefix="r15-role-fixtures-") as directory:
        root = pathlib.Path(directory)
        scenario = root / "confirm"
        scenario.mkdir()
        a = Scenario(scenario)
        assert "<REDACTED>" in a.cli("router-pppoe-ipv6", "--dry-run")
        a.cli("router-dhcp-ipv6", "--apply", "--rollback-timeout", "0", code=1)
        assert not a.state.exists()
        txn = a.apply()
        a.wait(txn, "pending")
        a.cli("router-dhcp-ipv6", "--apply", code=1)
        assert (a.config / "firewall").read_text() == "original firewall\n"
        a.cli("--confirm", txn)
        a.expire()
        a.wait(txn, "confirmed")
        assert (a.config / "network").read_text() == "new role\n"
        assert not (a.state / "active").exists()

        scenario = root / "expire"
        scenario.mkdir()
        b = Scenario(scenario)
        txn = b.apply()
        b.wait(txn, "pending")
        b.expire()
        b.wait(txn, "rolled-back")
        b.check_original()
        b.cli("--confirm", txn, code=1)

        scenario = root / "reload"
        scenario.mkdir()
        c = Scenario(scenario)
        (c.root / "fail-once").touch()
        txn = c.apply()
        c.wait(txn, "rolled-back")
        c.check_original()
        actions = (c.root / "service-log").read_text().splitlines()
        assert actions.count("/etc/init.d/firewall restart") == 2, actions
        c.expire()

        scenario = root / "stage"
        scenario.mkdir()
        d = Scenario(scenario)
        (d.root / "batch-error").touch()
        assert "Invalid role commands" in d.cli("router-dhcp-ipv6", "--apply", code=1)
        assert not (d.state / "active").exists()
        assert not (d.root / "service-log").exists()
        d.check_original()
        scenario = root / "ft"
        scenario.mkdir()
        e = Scenario(scenario)
        (e.root / "usteer-off").touch()
        assert "already enabled and running" in e.cli(
            "usteer-roaming", "--profile-file", e.private, "--apply", code=1)
        (e.root / "usteer-off").unlink()
        output = e.cli("usteer-roaming", "--profile-file", e.private, "--apply",
                       "--rollback-timeout", "60")
        txn = re.search(r"Transaction: (txn\.[a-zA-Z0-9]+)", output).group(1)
        e.wait(txn, "pending")
        assert (e.config / "wireless").read_text() == "new FT wireless\n"
        assert (e.config / "usteer").read_text() == "new FT usteer\n"
        assert (e.config / "network").read_text() == "original network\n"
        e.expire()
        e.wait(txn, "rolled-back")
        e.check_original()
        assert (e.root / "service-log").read_text().splitlines() == [
            "wifi reload", "/etc/init.d/usteer restart", "wifi reload", "/etc/init.d/usteer restart"
        ]
    print("Role and FT transaction host fixtures passed (validation, staging, locking, confirm, timeout, and failed reload).")


if __name__ == "__main__":
    main()
