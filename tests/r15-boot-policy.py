#!/usr/bin/env python3
"""Check the device boot policy and exercise actual LED code with host stubs."""
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
G6 = ROOT / "openwrt-overlay/g6-draft"
sys.path.insert(0, str(G6))
from r15_image import R15_BOOTARGS, verify_r15_bootargs

patch, = G6.glob("0002-*.patch")
content = patch.read_text()
assert "base-files/etc/uci-defaults/98_r15-firewall" not in content
assert "+CONFIG_PANIC_ON_OOPS=y" not in content
assert "+CONFIG_PANIC_TIMEOUT=3" not in content
assert 'oops=panic panic=3";' in content
verify_r15_bootargs(R15_BOOTARGS)
for broken in (b"", R15_BOOTARGS.replace(b"panic=3", b"panic=0"),
               R15_BOOTARGS.rstrip(b"\0") + b" panic=0\0",
               R15_BOOTARGS.replace(b"root=/dev/ubiblock0_2", b"root=/dev/ubiblock0_0")):
    try:
        verify_r15_bootargs(broken)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted wrong boot args")

section = next(p for p in re.split(r"(?=^diff --git )", content, flags=re.M)
               if p.splitlines()[0].endswith("/base-files/etc/diag.sh"))
script = "\n".join(line[1:] for line in section.splitlines()
                   if line.startswith("+") and not line.startswith("+++"))
mock = r"""
get_dt_led() { printf '%s\n' "$1"; }
led_off() { printf 'off %s\n' "$1"; }
status_led_off() { printf 'off %s\n' "$status_led"; }
status_led_blink_preinit() { printf 'preinit %s\n' "$status_led"; }
status_led_blink_preinit_regular() { printf 'regular %s\n' "$status_led"; }
"""
with tempfile.TemporaryDirectory() as tmp:
    compatible = Path(tmp) / "compatible"
    command = script.replace(". /lib/functions/leds.sh", mock)
    command = command.replace("/proc/device-tree/compatible", shlex.quote(str(compatible)))
    for board, want in (
        (b"dlink,r15-a1\0realtek,rtl8198d-soc\0",
         "off running\npreinit boot\noff boot\nregular running\n"),
        (b"dlink,r15-a10\0realtek,rtl8198d-soc\0", "preinit boot\nregular boot\n"),
        (b"buffalo,wsr-1500ax2s\0", "preinit boot\nregular boot\n"),
    ):
        compatible.write_bytes(board)
        p = subprocess.run(["sh", "-c", command + "\nset_state preinit\nset_state preinit_regular"],
                           check=True, capture_output=True, text=True, timeout=5)
        assert p.stdout == want, p.stdout
print("R15 boot policy fixtures passed: no legacy UCI overrides, exact boot args, board-scoped LED behavior.")
