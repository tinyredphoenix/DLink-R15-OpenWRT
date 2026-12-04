#!/bin/sh
# Offline verifier for openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin.
# Validates tar archive members before extraction, CONTROL metadata, uImage CRCs and size,
# LZMA 6.18.64 kernel + DTB, SquashFS rootfs perms/binaries, ELF MIPS32r2 and module ABI,
# firmware files, calibration parity, and .config/.manifest completeness.
set -eu

IMAGE=""
CONFIG_FILE=""
MANIFEST_FILE=""
UNSQUASHFS=""
KERNEL_CONFIG=""
MODULE_SYMVERS=""
CAL_RECORD=""
REQUIRE_CAL=1
ALLOW_EXTRA_MODS=0
PUBLIC_GENERIC=0

usage() {
  cat >&2 <<'EOF'
Usage: verify-release-image.sh --image <sysupgrade.bin> [options]
  --image <path>         Path to squashfs-sysupgrade.bin (required)
  --config <path>        Path to OpenWrt .config used for build (optional; fails if unreadable)
  --manifest <path>      Match exact installed package versions to this .manifest
  --kernel-config <path> Resolved kernel config (for full module linkage checks)
  --module-symvers <path> Matching build Module.symvers (requires --kernel-config)
  --unsquashfs <bin>     Path to unsquashfs4/unsquashfs binary (auto-detected)
  --calibration-record <path>  Private prepared record to verify on-image blob digests
  --allow-uncalibrated   Verify a compile-only image (calibration blobs must be absent)
  --public-generic       Check a self-calibrating public build (also pass --allow-uncalibrated)
  --allow-extra-mods     Allow non-R15 wireless/PHY modules (mt7915e, air_en8811h)
EOF
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --image) [ "$#" -ge 2 ] || usage; IMAGE=$2; shift 2 ;;
    --config) [ "$#" -ge 2 ] || usage; CONFIG_FILE=$2; shift 2 ;;
    --manifest) [ "$#" -ge 2 ] || usage; MANIFEST_FILE=$2; shift 2 ;;
    --kernel-config) [ "$#" -ge 2 ] || usage; KERNEL_CONFIG=$2; shift 2 ;;
    --module-symvers) [ "$#" -ge 2 ] || usage; MODULE_SYMVERS=$2; shift 2 ;;
    --unsquashfs) [ "$#" -ge 2 ] || usage; UNSQUASHFS=$2; shift 2 ;;
    --calibration-record) [ "$#" -ge 2 ] || usage; CAL_RECORD=$2; shift 2 ;;
    --allow-uncalibrated) REQUIRE_CAL=0; shift ;;
    --public-generic) PUBLIC_GENERIC=1; shift ;;
    --allow-extra-mods) ALLOW_EXTRA_MODS=1; shift ;;
    *) usage ;;
  esac
done

[ -n "$IMAGE" ] && [ -r "$IMAGE" ] || { echo "Missing readable --image" >&2; exit 2; }
if [ -n "$CONFIG_FILE" ] && [ ! -r "$CONFIG_FILE" ]; then
  echo "ERROR: supplied --config is unreadable: $CONFIG_FILE" >&2; exit 2
fi
if [ -n "$MANIFEST_FILE" ] && [ ! -r "$MANIFEST_FILE" ]; then
  echo "ERROR: supplied --manifest is unreadable: $MANIFEST_FILE" >&2; exit 2
fi
if [ -n "$KERNEL_CONFIG$MODULE_SYMVERS" ] &&
   { [ ! -r "$KERNEL_CONFIG" ] || [ ! -r "$MODULE_SYMVERS" ]; }; then
  echo "ERROR: full ABI verification needs readable --module-symvers and --kernel-config" >&2; exit 2
fi
if [ -n "$CAL_RECORD" ] && { [ "$REQUIRE_CAL" -eq 0 ] || [ ! -r "$CAL_RECORD" ]; }; then
  echo "ERROR: --calibration-record requires a calibrated image and readable private JSON" >&2
  exit 2
fi
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 2; }

if [ -z "$UNSQUASHFS" ]; then
  if command -v unsquashfs4 >/dev/null 2>&1; then
    UNSQUASHFS=$(command -v unsquashfs4)
  elif command -v unsquashfs >/dev/null 2>&1; then
    UNSQUASHFS=$(command -v unsquashfs)
  else
    img_dir=$(dirname -- "$IMAGE")
    top_cand=$(CDPATH='' cd -- "$img_dir/../../../../staging_dir/host/bin" 2>/dev/null && pwd || true)
    if [ -n "$top_cand" ] && [ -x "$top_cand/unsquashfs4" ]; then
      UNSQUASHFS="$top_cand/unsquashfs4"
    fi
  fi
fi
[ -n "$UNSQUASHFS" ] && [ -x "$UNSQUASHFS" ] || { echo "unsquashfs4/unsquashfs not found; pass --unsquashfs" >&2; exit 2; }

TMP=$(mktemp -d)
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

echo "=== 1. Validate sysupgrade tar structure & metadata ==="
sha256sum "$IMAGE" 2>/dev/null || shasum -a 256 "$IMAGE"

script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
python3 - "$IMAGE" "$TMP" "$script_dir" <<'PYCODE'
import pathlib, sys, tarfile

sys.path.insert(0, sys.argv[3])
from r15_image import extract_sysupgrade

try:
    extract_sysupgrade(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
except (OSError, ValueError, tarfile.TarError) as exc:
    raise SystemExit(f"ERROR: {exc}") from exc
PYCODE

sys_dir="$TMP/sysupgrade-dlink_r15-a1"
echo "CONTROL OK: BOARD=dlink_r15-a1"
echo "=== 2. Verify uImage CRCs, R15 address, LZMA, release and structural DTB ==="
krel=$(python3 - "$sys_dir/kernel" "$script_dir" <<'PY'
import pathlib, struct, sys

sys.path.insert(0, sys.argv[2])
from r15_image import MAX_KERNEL, decode_kernel, verify_board_factory_macs, verify_r15_bootargs

data = pathlib.Path(sys.argv[1]).read_bytes()
try:
    decomp, kver, ih_hcrc, ih_dcrc = decode_kernel(data)
except ValueError as exc:
    raise SystemExit(f"ERROR: {exc}") from exc
ksize, max_sz = len(data), MAX_KERNEL

from r15_fdt import appended_fdt

props, dtb_off = appended_fdt(decomp)
root_compat = props.get(("/", "compatible"), b"").split(b"\x00")
if b"dlink,r15-a1" not in root_compat:
    raise SystemExit(f"ERROR: FDT / compatible missing dlink,r15-a1: {root_compat!r}")
if b"D-Link R15 A1" not in props.get(("/", "model"), b""):
    raise SystemExit("ERROR: FDT / model missing D-Link R15 A1")
try:
    verify_r15_bootargs(props.get(("/chosen", "bootargs"), b""))
    verify_board_factory_macs(props)
except ValueError as exc:
    raise SystemExit(f"ERROR: {exc}") from exc
if not any("ramoops" in np_ for (np_, _pn) in props):
    raise SystemExit("ERROR: FDT missing parsed ramoops node")

print(f"KERNEL OK: kver={kver} size={ksize} (<={max_sz}), hcrc={ih_hcrc:#x}, dcrc={ih_dcrc:#x}, dtb_off={dtb_off:#x}", file=sys.stderr)
print(kver)
PY
)

echo "=== 3. Unpack SquashFS rootfs and verify files, perms, ELF ABI & modules ==="
rootfs="$TMP/squashfs-root"
# Inspect the expected console inode without creating a host character device.
LC_ALL=C TZ=UTC "$UNSQUASHFS" -lln "$sys_dir/root" >"$TMP/rootfs.list"
python3 "$script_dir/r15_build_permissions.py" squashfs-list "$TMP/rootfs.list"
if ! awk '
  substr($1, 1, 1) ~ /^[bcps]/ {
    if (NF == 7 && $1 == "crw-------" && $2 == "0/0" &&
        $3 == "5," && $4 == "1" && $7 == "squashfs-root/dev/console") {
      console++
    } else {
      print "ERROR: unexpected special rootfs inode: " $0
      bad = 1
    }
  }
  END {
    if (console != 1) {
      print "ERROR: expected one root-owned 0600 /dev/console (5,1)"
      bad = 1
    }
    exit bad
  }
' "$TMP/rootfs.list" >&2; then
  exit 1
fi
"$UNSQUASHFS" -d "$rootfs" -f -excludes "$sys_dir/root" dev/console >/dev/null
echo "SPECIAL INODES OK: console validated without creating a device"

world_wr=$(find "$rootfs" \( -path "$rootfs/tmp" -o -path "$rootfs/var" \) -prune -o -perm -0002 ! -type l -print)
if [ -n "$world_wr" ]; then
  echo "ERROR: world-writable files found in rootfs (umask 022 violated):" >&2
  printf '%s\n' "$world_wr" >&2
  exit 1
fi
echo "PERMISSIONS OK: zero world-writable rootfs entries"
case "$(readlink "$rootfs/bin/stat")" in
  /usr/libexec/stat-coreutils|../usr/libexec/stat-coreutils) ;;
  *) echo "ERROR: target stat alternative missing (required by R15 diagnostics)" >&2; exit 1 ;;
esac
[ -f "$rootfs/usr/libexec/stat-coreutils" ] && [ -x "$rootfs/usr/libexec/stat-coreutils" ] ||
  { echo "ERROR: target stat executable missing" >&2; exit 1; }
grep -Fxq 'author=tinyredphoenix' "$rootfs/etc/r15-build-info" ||
  { echo "ERROR: R15 author identity missing" >&2; exit 1; }


for rel in \
  lib/preinit/00_preinit.conf \
  lib/preinit/08_r15_preinit_failsafe \
  lib/preinit/41_r15_preinit_cleanup \
  lib/preinit/99_15_failsafe_logs \
  lib/upgrade/platform.sh \
  lib/upgrade/r15.sh \
  lib/r15-log-common.sh \
  etc/board.d/01_leds \
  etc/board.d/02_network \
  etc/diag.sh \
  etc/uci-defaults/30_uboot-envtools \
  etc/uci-defaults/95_r15-irq-affinity \
  etc/hotplug.d/net/99-r15-irq-affinity \
  etc/hotplug.d/iface/99-r15-irq-affinity \
  etc/init.d/r15-irq-affinity \
  etc/init.d/r15-crashlog \
  etc/init.d/r15-logger \
  etc/init.d/r15-led \
  usr/sbin/r15-led \
  usr/sbin/r15-logger \
  sbin/usteerd \
  usr/sbin/wpad \
  usr/bin/iperf3 \
  usr/bin/util-linux-flock \
  usr/bin/wg \
  lib/firmware/rtlwifi/rtl8192fufw.bin \
  lib/firmware/rtw89/rtw8852a_fw.bin \
  lib/modules/6.18.64/rtl8192fe.ko \
  lib/modules/6.18.64/r15_efuse_nvmem.ko \
  lib/modules/6.18.64/rtw89_core.ko \
  lib/modules/6.18.64/rtw89_pci.ko \
  lib/modules/6.18.64/rtw89_8852a.ko \
  lib/modules/6.18.64/rtw89_8852ae.ko \
  lib/modules/6.18.64/mac80211.ko \
  lib/modules/6.18.64/cfg80211.ko \
  lib/modules/6.18.64/wireguard.ko \
  lib/modules/6.18.64/sch_cake.ko
do
  [ -e "$rootfs/$rel" ] || { echo "ERROR: missing required rootfs path: $rel" >&2; exit 1; }
done

for service in S13r15-crashlog S97r15-logger S98r15-led; do
  name=${service#S??}
  [ "$(readlink "$rootfs/etc/rc.d/$service")" = "../init.d/$name" ] ||
  [ "$(readlink "$rootfs/etc/rc.d/$service")" = "/etc/init.d/$name" ] ||
    { echo "ERROR: missing enabled R15 service: $service" >&2; exit 1; }
done
for rel in 96_r15-crashlog 97_r15-logger; do
  legacy="$rootfs/etc/uci-defaults/$rel"
  if [ -e "$legacy" ] || [ -L "$legacy" ]; then
    echo "ERROR: obsolete first-boot diagnostic default: $rel" >&2
    exit 1
  fi
done

for rel in etc/uci-defaults/99_r15-led etc/hotplug.d/iface/99-r15-led etc/hotplug.d/net/99-r15-led; do
  if [ -e "$rootfs/$rel" ] || [ -L "$rootfs/$rel" ]; then
    echo "ERROR: competing legacy LED writer: $rel" >&2
    exit 1
  fi
done

# This obsolete default mutated operator-owned network and firewall UCI.
legacy_defaults="$rootfs/etc/uci-defaults/98_r15-firewall"
if [ -e "$legacy_defaults" ] || [ -L "$legacy_defaults" ]; then
  echo "ERROR: obsolete R15 firewall/packet-steering defaults present" >&2
  exit 1
fi

legacy_cleanup="$rootfs/lib/preinit/98_r15_preinit_cleanup"
if [ -e "$legacy_cleanup" ] || [ -L "$legacy_cleanup" ]; then
  echo "ERROR: obsolete late preinit bridge cleanup present" >&2
  exit 1
fi

for exe in \
  etc/init.d/r15-irq-affinity \
  etc/init.d/r15-crashlog \
  etc/init.d/r15-logger \
  etc/init.d/r15-led \
  usr/sbin/r15-led \
  usr/sbin/r15-logger \
  sbin/usteerd \
  usr/sbin/wpad \
  usr/bin/iperf3 \
  usr/bin/util-linux-flock \
  usr/bin/wg
do
  [ -x "$rootfs/$exe" ] || { echo "ERROR: required executable lacks +x bit: $exe" >&2; exit 1; }
done

grep -qx 'fs_failsafe_wait_timeout=10' "$rootfs/lib/preinit/00_preinit.conf" || {
  echo "ERROR: fs_failsafe_wait_timeout=10 missing in 00_preinit.conf" >&2; exit 1
}
for hook in dlink_r15_a1_check_image dlink_r15_a1_do_upgrade; do
  grep -q "$hook" "$rootfs/lib/upgrade/platform.sh" &&
    grep -q "^${hook}() {" "$rootfs/lib/upgrade/r15.sh" || {
      echo "ERROR: R15 platform hook or implementation missing: $hook" >&2; exit 1
    }
done
grep -q 'dlink,r15-a1' "$rootfs/etc/uci-defaults/30_uboot-envtools" || {
  echo "ERROR: dlink,r15-a1 entry missing in 30_uboot-envtools" >&2; exit 1
}

first_class="$script_dir/../target/linux/realtek/rtl960x/base-files"
for rel in lib/upgrade/r15.sh lib/r15-log-common.sh \
  lib/preinit/08_r15_preinit_failsafe lib/preinit/41_r15_preinit_cleanup lib/preinit/99_15_failsafe_logs \
  etc/init.d/r15-irq-affinity etc/init.d/r15-crashlog etc/init.d/r15-logger etc/init.d/r15-led \
  usr/sbin/r15-led usr/sbin/r15-logger; do
  [ -f "$rootfs/$rel" ] && [ ! -L "$rootfs/$rel" ] && cmp -s "$rootfs/$rel" "$first_class/$rel" ||
    { echo "ERROR: exact release source/installed-file match failed: $rel" >&2; exit 1; }
done

set -- "$rootfs" "$krel"
[ -z "$MANIFEST_FILE" ] || set -- "$@" --manifest "$MANIFEST_FILE"
[ -z "$MODULE_SYMVERS" ] || set -- "$@" --symvers "$MODULE_SYMVERS" --kernel-config "$KERNEL_CONFIG"
[ "$REQUIRE_CAL" -eq 0 ] || set -- "$@" --calibrated
[ "$ALLOW_EXTRA_MODS" -eq 0 ] || set -- "$@" --allow-extra
python3 "$script_dir/r15_release_artifacts.py" "$@"

echo "=== 4. Verify firmware & calibration provisioning ==="
cal_helpers=$(CDPATH='' cd -- "$script_dir/../../stage2-cal" && pwd)
python3 - "$rootfs" "$REQUIRE_CAL" "$cal_helpers" "$CAL_RECORD" <<'PYCODE'
import pathlib, sys

sys.path.insert(0, sys.argv[3])
from r15_calibration import validate_efuse, validate_r15c
from prepare_r15_calibration import digest, read_record

rootfs = pathlib.Path(sys.argv[1])
req_cal = int(sys.argv[2])
fw24 = rootfs / "lib/firmware/rtlwifi/rtl8192fufw.bin"
if fw24.stat().st_size != 31136:
    raise SystemExit(f"ERROR: rtl8192fufw.bin size {fw24.stat().st_size} != 31136")
cal24 = rootfs / "lib/firmware/rtlwifi/r15-8192fe-cal.bin"
cal5 = rootfs / "lib/firmware/rtw89/r15-8852ae-efuse.bin"
if req_cal and (not cal24.is_file() or not cal5.is_file()):
    raise SystemExit("ERROR: required 2.4/5 GHz calibration file missing")
if not req_cal and any(path.exists() or path.is_symlink() for path in (cal24, cal5)):
    raise SystemExit("ERROR: compile-only image contains unit calibration")
try:
    if req_cal:
        blob24, blob5 = cal24.read_bytes(), cal5.read_bytes()
        validate_r15c(blob24)
        a, b = validate_efuse(blob5)
        if sys.argv[4]:
            expected = read_record(pathlib.Path(sys.argv[4]))["generated_sha256"]
            actual = {cal24.name: digest(blob24), cal5.name: digest(blob5)}
            if expected != actual:
                raise ValueError("on-image calibration SHA-256 differs from the prepared unit record")
        print("CAL 2.4G OK: R15C v1 / RFE 3")
        print(f"CAL 5G OK: RFE 50 / TSSI coverage A={a}/14 B={b}/14")
except (KeyError, OSError, ValueError) as exc:
    raise SystemExit(f"ERROR: {exc}") from exc
PYCODE

if [ -n "$CONFIG_FILE" ]; then
  echo "=== 5. Verify build .config symbols ==="
  for sym in \
    CONFIG_TARGET_realtek_rtl960x_DEVICE_dlink_r15-a1=y \
    CONFIG_TARGET_ROOTFS_SQUASHFS=y \
    CONFIG_TARGET_PREINIT_TIMEOUT=10 \
    CONFIG_PACKAGE_kmod-r15-efuse-nvmem=y \
    CONFIG_PACKAGE_kmod-rtw89-8852ae=y \
    CONFIG_PACKAGE_kmod-rtl8192fe=y \
    CONFIG_PACKAGE_rtl8192fu-firmware=y \
    CONFIG_PACKAGE_wpad-mbedtls=y \
    CONFIG_PACKAGE_kmod-wireguard=y \
    CONFIG_PACKAGE_wireguard-tools=y \
    CONFIG_PACKAGE_luci=y \
    CONFIG_PACKAGE_sqm-scripts=y \
    CONFIG_PACKAGE_usteer=y \
    CONFIG_PACKAGE_flock=y \
    CONFIG_PACKAGE_coreutils-stat=y \
    CONFIG_PACKAGE_iperf3=y
  do
    grep -qx "$sym" "$CONFIG_FILE" || { echo "ERROR: .config missing $sym" >&2; exit 1; }
  done
  if [ "$ALLOW_EXTRA_MODS" -eq 0 ]; then
    for bad_sym in CONFIG_PACKAGE_kmod-mt7915e=y CONFIG_PACKAGE_mt7981-wo-firmware=y CONFIG_PACKAGE_airoha-en8811h-firmware=y CONFIG_PACKAGE_eip197-mini-firmware=y CONFIG_PACKAGE_kmod-phy-airoha-en8811h=y; do
      if grep -qx "$bad_sym" "$CONFIG_FILE"; then
        echo "ERROR: .config contains unwanted package $bad_sym" >&2
        exit 1
      fi
    done
  fi
  echo ".config CHECK OK"
fi

if [ -n "$MANIFEST_FILE" ]; then
  echo "=== 6. Verify manifest packages ==="
  for pkg in kernel kmod-rtl8192fe rtl8192fu-firmware kmod-r15-efuse-nvmem kmod-rtw89-8852ae wpad-mbedtls luci sqm-scripts usteer iperf3 flock iw jsonfilter ubus uci wireguard-tools firewall4 uboot-envtools ethtool; do
    grep -q "^${pkg} " "$MANIFEST_FILE" || { echo "ERROR: manifest missing $pkg" >&2; exit 1; }
  done
  echo "MANIFEST CHECK OK"
fi

if [ "$PUBLIC_GENERIC" -eq 1 ]; then
  [ "$REQUIRE_CAL" -eq 0 ]
  python3 "$script_dir/r15_public_images.py" squashfs "$rootfs" "$sys_dir/kernel"
fi

echo "IMAGE VERIFICATION PASSED: $IMAGE"
