#!/usr/bin/env python3
"""Host scenarios for the production R15 preinit hooks, without mount or net access."""
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "openwrt-overlay/target/linux/realtek/rtl960x/base-files/lib/preinit"
COMMON = r"""
board_name() { printf '%s\n' dlink,r15-a1; }
boot_hook_add() { :; }
"""
BRIDGE = r"""
pi_ifname=original-pi
ifname=original-if
ip() {
    case "$2:$4:${5:-}" in
    show:eth0:|show:lan2:) printf '%s\n' 'eth: <BROADCAST,UP,LOWER_UP>' ;;
    show:*:) printf '%s\n' 'eth: <BROADCAST,LOWER_UP>' ;;
    set:*:*) printf 'set %s %s\n' "$4" "$5" >>"$actions" ;;
    delete:br-preinit:) printf '%s\n' 'delete br-preinit' >>"$actions"
        [ "$fault" != failure ] ;;
    *) return 1 ;;
    esac
}
brctl() {
    case "$1" in
    addbr)
        [ "$fault" != exists ] || return 1
        mkdir -p "$r15_preinit_sysnet/$2"
        printf '%s\n' 12 >"$r15_preinit_sysnet/$2/ifindex"
        ;;
    addif)
        [ "$fault:$3" != partial:lan2 ] ;;
    *) return 1 ;;
    esac
}
r15_preinit_setup_lan_bridge
setup_rc=$?
if [ "$fault" = replacement ]; then printf '%s\n' 13 >"$r15_preinit_sysnet/br-preinit/ifindex"; fi
if [ "$fault" = failsafe ]; then FAILSAFE=true; fi
r15_preinit_cleanup
printf 'setup=%s cleanup=%s pi=%s if=%s\n' "$setup_rc" "$?" "$pi_ifname" "$ifname"
"""
MOUNT = r"""
find_mtd_index() { printf '%s\n' 5; }
mount() {
    printf '%s\n' "$*" >>"$actions"
    case "$2" in
    ubifs)
        printf 'ubi0:rootfs_data %s ubifs %s 0 0\n' "$r15_rec_rootro" "$mount_opts" >>"$r15_rec_mounts"
        ;;
    pstore)
        if [ "$pstore_fault" != wrong ]; then
            printf 'pstore %s pstore rw 0 0\n' "$r15_rec_pstore" >>"$r15_rec_mounts"
        fi
        ;;
    *) return 1 ;;
    esac
}
"""


class Preinit(unittest.TestCase):
    def setup(self, base):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.actions = self.tmp / "actions"
        self.actions.touch()
        self.status = self.tmp / "status"
        self.mounts = self.tmp / "mounts"
        self.mounts.touch()
        self.rootro = self.tmp / "rootfs_data_ro"
        self.pstore = self.tmp / "pstore"
        self.ubi = self.tmp / "ubi"
        if base == "mount":
            for key, val in (("ubi0/mtd_num", "5"), ("ubi0_3/name", "rootfs_data")):
                f = self.ubi / key
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(val + "\n")

    def invoke(self, names, variables, code):
        scripts = "".join((HOOK / n).read_text().replace(". /lib/functions.sh", "") + "\n" for n in names)
        vars_ = {"actions": self.actions} | variables
        args = "\n".join(f"{k}={shlex.quote(str(v))}" for k, v in vars_.items())
        return subprocess.run(["sh", "-c", COMMON + scripts + args + "\n" + code],
                              capture_output=True, text=True, timeout=8)

    def bridge(self, fault=""):
        self.setup("bridge")
        return self.invoke(("08_r15_preinit_failsafe", "41_r15_preinit_cleanup"),
                           dict(r15_preinit_sysnet=self.tmp / "net",
                                r15_preinit_status=self.status, fault=fault), BRIDGE)

    def mount(self, check="r15_recovery_mount_overlay", **env):
        return self.invoke(("99_15_failsafe_logs",),
                           dict(r15_rec_mounts=self.mounts, r15_rec_ubi=self.ubi,
                                r15_rec_rootro=self.rootro, r15_rec_pstore=self.pstore,
                                mount_opts="ro,noatime", pstore_fault="") | env, MOUNT + check)

    def test_restores_both_previous_names_and_only_raised_links(self):
        p = self.bridge()
        self.assertIn("setup=0 cleanup=0 pi=original-pi if=original-if", p.stdout)
        actions = self.actions.read_text()
        self.assertIn("delete br-preinit", actions)
        self.assertIn("set lan1 down", actions)
        self.assertNotIn("set eth0 down", actions)
        self.assertNotIn("set lan2 down", actions)

    def test_existing_bridge_not_modified(self):
        p = self.bridge("exists")
        self.assertIn("setup=1 cleanup=0 pi=original-pi", p.stdout)
        self.assertEqual(self.actions.read_text(), "")

    def test_partial_availability_is_explicit(self):
        p = self.bridge("partial")
        self.assertIn("setup=0 cleanup=0", p.stdout)
        self.assertIn("setup:partial\njoined: lan1 lan3\nfailed: lan2", self.status.read_text())

    def test_failsafe_keeps_bridge(self):
        p = self.bridge("failsafe")
        self.assertIn("pi=br-preinit if=br-preinit", p.stdout)
        self.assertNotIn("delete", self.actions.read_text())

    def test_replaced_bridge_not_deleted(self):
        p = self.bridge("replacement")
        self.assertIn("cleanup=1", p.stdout)
        self.assertNotIn("delete", self.actions.read_text())
        self.assertIn("identity changed", self.status.read_text())

    def test_failed_cleanup_does_not_down_ports(self):
        p = self.bridge("failure")
        self.assertIn("cleanup=1", p.stdout)
        self.assertNotIn(" down", self.actions.read_text())
        self.assertIn("could not remove", self.status.read_text())

    def test_readonly_mount_and_matching_source(self):
        self.setup("mount")
        self.assertEqual(self.mount().returncode, 0)
        self.assertIn("-t ubifs -o ro,noatime", self.actions.read_text())

    def test_readwrite_mount_is_not_evidence(self):
        self.setup("mount")
        p = self.mount(mount_opts="rw,noatime")
        self.assertNotEqual(p.returncode, 0)

    def test_does_not_overmount_unrelated_filesystem(self):
        self.setup("mount")
        self.mounts.write_text(f"tmpfs {self.rootro} tmpfs rw 0 0\n")
        self.assertNotEqual(self.mount().returncode, 0)
        self.assertEqual(self.actions.read_text(), "")

    def test_wrong_mtd_is_not_attached(self):
        self.setup("mount")
        (self.ubi / "ubi0/mtd_num").write_text("6\n")
        self.assertNotEqual(self.mount().returncode, 0)
        self.assertEqual(self.actions.read_text(), "")

    def test_empty_directory_is_not_pstore(self):
        self.setup("mount")
        self.pstore.mkdir()
        p = self.mount("r15_recovery_mount_pstore", pstore_fault="wrong")
        self.assertNotEqual(p.returncode, 0)

    def test_missing_mount_table_is_not_absence(self):
        self.setup("mount")
        self.mounts.unlink()
        self.assertNotEqual(self.mount("r15_recovery_mount_pstore").returncode, 0)
        self.assertEqual(self.actions.read_text(), "")


if __name__ == "__main__":
    unittest.main()
