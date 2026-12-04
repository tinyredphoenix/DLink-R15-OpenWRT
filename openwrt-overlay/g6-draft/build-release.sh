#!/bin/sh
# Single-tree reproducible builder for the D-Link R15 A1 OpenWrt 6.18.64 SquashFS image.
# Preflights all inputs and pinned OpenWrt/feed commits before staging openwrt-overlay,
# compiles cleanly, runs verify-release-image.sh, and writes a provenance manifest.
set -eu
umask 022
export PYTHONDONTWRITEBYTECODE=1

OPENWRT_REV="5fb8f35f600bd62eae98e20783343972ecfd96ed"
PACKAGES_REV="b8aaef49a306783d6c5b96e7fdb19338ad53695a"
LUCI_REV="48f93bd9beb6060f9950b261e494f16f572e1a2b"

script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
overlay_dir=$(CDPATH='' cd -- "$script_dir/.." && pwd)
repo_root=$(CDPATH='' cd -- "$overlay_dir/.." && pwd)

OPENWRT_DIR=""
CONFIG_XML=""
CAL_DIR=""
CAL_RECORD=""
SSH_KEYS=""
EXTRA_FILES=""
ALLOW_UNCAL=0
PUBLIC_MODE=""
USE_CCACHE=0
ALLOW_DIRTY=0
CLEAN_BUILD=0
UPDATE_FEEDS=0
JOBS=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)

usage() {
  cat >&2 <<'EOF'
Usage: build-release.sh --openwrt-dir <dir> [options]
  --openwrt-dir <dir>    OpenWrt checkout at pinned commit (required)
  --config-xml <xml>     OEM config_hs.xml to generate 2.4G/5G calibration blobs
  --cal-dir <dir>        Directory with pre-generated r15-8852ae-efuse.bin & r15-8192fe-cal.bin
  --calibration-record <file>  Private unit and SHA-256 JSON (required for calibrated builds)
  --public-mode <mode>   Build generic squashfs or initramfs; no site inputs
  --allow-uncalibrated   Build without unit calibration blobs (not for normal R15 flashing)
  --ccache               Use OpenWrt ccache for a generic SquashFS build
  --allow-dirty          Allow dirty/untracked overlay checkout (development only)
  --ssh-keys <file>      Optional dropbear authorized_keys file to stage in files/etc/dropbear/
  --extra-files <dir>    Optional extra overlay files directory
  --update-feeds         Re-index the existing pinned feeds without fetching different revisions
  --clean                Remove R15 target objects/output (not host tools or cross-toolchain)
  --jobs <n>             Parallel make jobs (default: nproc)
EOF
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --openwrt-dir) [ "$#" -ge 2 ] || usage; OPENWRT_DIR=$2; shift 2 ;;
    --config-xml) [ "$#" -ge 2 ] || usage; CONFIG_XML=$2; shift 2 ;;
    --cal-dir) [ "$#" -ge 2 ] || usage; CAL_DIR=$2; shift 2 ;;
    --calibration-record) [ "$#" -ge 2 ] || usage; CAL_RECORD=$2; shift 2 ;;
    --public-mode)
      [ "$#" -ge 2 ] && [ -z "$PUBLIC_MODE" ] || usage
      case "$2" in squashfs|initramfs) PUBLIC_MODE=$2 ;; *) usage ;; esac
      ALLOW_UNCAL=1; shift 2 ;;
    --allow-uncalibrated) ALLOW_UNCAL=1; shift ;;
    --ccache) USE_CCACHE=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    --ssh-keys) [ "$#" -ge 2 ] || usage; SSH_KEYS=$2; shift 2 ;;
    --extra-files) [ "$#" -ge 2 ] || usage; EXTRA_FILES=$2; shift 2 ;;
    --update-feeds) UPDATE_FEEDS=1; shift ;;
    --reset-overlay) echo "Use a fresh pinned worktree; destructive source reset is no longer supported." >&2; exit 2 ;;
    --clean) CLEAN_BUILD=1; shift ;;
    --jobs) [ "$#" -ge 2 ] || usage; JOBS=$2; shift 2 ;;
    *) usage ;;
  esac
done

echo "=== 0. Preflight arguments, inputs, and pinned revisions ==="
[ "$USE_CCACHE" -eq 0 ] || [ "$PUBLIC_MODE" = squashfs ] ||
  { echo "Compiler caching is only enabled for the generic SquashFS profile" >&2; exit 2; }
[ -n "$OPENWRT_DIR" ] && [ -d "$OPENWRT_DIR/scripts" ] || usage
OPENWRT_DIR=$(CDPATH='' cd -- "$OPENWRT_DIR" && pwd -P)
case "$JOBS" in ''|0*|*[!0-9]*) usage ;; esac
[ "${#JOBS}" -le 3 ] || usage
[ "$OPENWRT_DIR" != "$repo_root" ] &&
  [ "$(git -C "$OPENWRT_DIR" rev-parse --show-toplevel)" = "$OPENWRT_DIR" ] ||
  { echo "Select a dedicated pinned OpenWrt Git worktree" >&2; exit 2; }
mkdir "$OPENWRT_DIR/.r15-build.lock" ||
  { echo "Build lock exists; verify no active build before removing a stale lock" >&2; exit 1; }
# Keep the lock outside the tracked tree listing, but clean it on every exit.
tmp_work=
cleanup() {
  [ -z "$tmp_work" ] || rm -rf -- "$tmp_work"
  rmdir "$OPENWRT_DIR/.r15-build.lock"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
tmp_work=$(mktemp -d)

if [ -n "$CONFIG_XML" ] && [ -n "$CAL_DIR" ]; then
  echo "Pass either --config-xml or --cal-dir, not both" >&2; exit 2
fi
if [ "$ALLOW_UNCAL" -eq 1 ] &&
   { [ -n "$CONFIG_XML" ] || [ -n "$CAL_DIR" ] || [ -n "$CAL_RECORD" ] ||
     [ -n "$SSH_KEYS" ] || [ -n "$EXTRA_FILES" ]; }; then
  echo "Generic and compile-only builds cannot take calibration or site inputs" >&2
  exit 2
fi
if [ -z "$CONFIG_XML" ] && [ -z "$CAL_DIR" ] && [ "$ALLOW_UNCAL" -eq 0 ]; then
  echo "Calibration input required: pass --config-xml, --cal-dir, or --allow-uncalibrated" >&2
  exit 2
fi
if [ "$ALLOW_UNCAL" -eq 0 ] && [ -z "$CAL_RECORD" ]; then
  echo "Calibrated builds require a private --calibration-record" >&2; exit 2
fi
if [ -n "$SSH_KEYS" ] && [ ! -r "$SSH_KEYS" ]; then
  echo "Missing readable --ssh-keys: $SSH_KEYS" >&2; exit 2
fi
if [ -n "$EXTRA_FILES" ]; then
  [ -d "$EXTRA_FILES" ] && [ ! -L "$EXTRA_FILES" ] || {
    echo "--extra-files must be a real directory" >&2; exit 2
  }
  extras_bad=$(find "$EXTRA_FILES" ! -type f ! -type d -print) || exit 2
  [ -z "$extras_bad" ] || { echo "--extra-files must contain only directories and regular files" >&2; exit 2; }
  for rel in lib/firmware/rtw89/r15-8852ae-efuse.bin lib/firmware/rtlwifi/r15-8192fe-cal.bin; do
    [ ! -e "$EXTRA_FILES/$rel" ] ||
      { echo "--extra-files cannot provide R15 calibration blobs" >&2; exit 2; }
  done
fi
if [ -e "$OPENWRT_DIR/files" ] || [ -L "$OPENWRT_DIR/files" ]; then
  echo "Refusing existing OpenWrt files/ overlay; use a fresh pinned worktree" >&2; exit 2
fi

actual_ow=$(git -C "$OPENWRT_DIR" rev-parse HEAD)
[ "$actual_ow" = "$OPENWRT_REV" ] || {
  echo "ERROR: OPENWRT_DIR HEAD=$actual_ow != expected $OPENWRT_REV" >&2; exit 1
}

if [ "$ALLOW_DIRTY" -eq 1 ]; then
  python3 "$script_dir/r15_release_provenance.py" "$repo_root" --allow-dirty > "$tmp_work/source.json"
else
  python3 "$script_dir/r15_release_provenance.py" "$repo_root" > "$tmp_work/source.json"
fi
for rel in rtl8192fe efuse-nvmem; do
  loose=$(git -C "$repo_root" ls-files --others -- "openwrt-overlay/$rel")
  [ -z "$loose" ] || { echo "Untracked or ignored driver inputs in $rel" >&2; exit 1; }
done
[ -z "$(git -C "$OPENWRT_DIR" status --porcelain --untracked-files=all)" ] ||
  { echo "OpenWrt checkout must be clean before staging" >&2; exit 1; }
for rel in target/linux/realtek package/kernel/rtl8192fe package/kernel/r15-efuse-nvmem package/kernel/mac80211 package/utils/r15-calibration; do
  ignored=$(git -C "$OPENWRT_DIR" ls-files --others --ignored --exclude-standard -- "$rel")
  [ -z "$ignored" ] || { echo "Ignored build inputs in $rel; use a fresh worktree" >&2; exit 1; }
done
for fdir_pair in "feeds/packages:$PACKAGES_REV" "feeds/luci:$LUCI_REV"; do
  fdir=${fdir_pair%:*}
  frev=${fdir_pair#*:}
  feed_root="$OPENWRT_DIR/$fdir"
  [ "$(git -C "$feed_root" rev-parse --show-toplevel)" = "$feed_root" ] &&
    [ "$(git -C "$feed_root" rev-parse HEAD)" = "$frev" ] &&
    [ -z "$(git -C "$feed_root" status --porcelain --untracked-files=all)" ] ||
    { echo "ERROR: $fdir must be a clean checkout at $frev" >&2; exit 1; }
done
python3 "$script_dir/r15_build_permissions.py" checkout "$OPENWRT_DIR" \
  "$OPENWRT_DIR/feeds/packages" "$OPENWRT_DIR/feeds/luci"
check_fresh_target() {
  for dir in build_dir staging_dir bin bin/targets bin/targets/realtek bin/packages; do
    [ ! -L "$OPENWRT_DIR/$dir" ] ||
      { echo "Refusing linked build output parent $dir" >&2; return 1; }
  done
  for dir in build_dir/target-mips_24kc_musl staging_dir/target-mips_24kc_musl bin/targets/realtek/rtl960x bin/packages/mips_24kc; do
    if [ -e "$OPENWRT_DIR/$dir" ] || [ -L "$OPENWRT_DIR/$dir" ]; then
      [ "$CLEAN_BUILD" -eq 1 ] ||
        { echo "Existing target output $dir; use --clean or a fresh target workspace" >&2; return 1; }
      rm -rf -- "$OPENWRT_DIR/$dir"
    fi
  done
}
if [ -e "$OPENWRT_DIR/.config" ] && [ "$CLEAN_BUILD" -eq 0 ]; then
  echo "Existing OpenWrt .config; select --clean or a fresh target workspace" >&2
  exit 1
fi

tmp_cal=
if [ "$ALLOW_UNCAL" -eq 0 ]; then
  tmp_cal="$tmp_work/calibration"
  mkdir -m 0700 "$tmp_cal"
  if [ -n "$CONFIG_XML" ]; then
    python3 "$repo_root/stage2-cal/prepare_r15_calibration.py" prepare \
      --record "$CAL_RECORD" --xml "$CONFIG_XML" --output "$tmp_cal"
  else
    python3 "$repo_root/stage2-cal/prepare_r15_calibration.py" prepare \
      --record "$CAL_RECORD" --blobs "$CAL_DIR" --output "$tmp_cal"
  fi
fi

echo "=== 1. Prepare clean tree and pinned feeds in $OPENWRT_DIR ==="
check_fresh_target
if [ "$UPDATE_FEEDS" -eq 1 ]; then
  (cd "$OPENWRT_DIR" && ./scripts/feeds update -i packages luci)
fi
(cd "$OPENWRT_DIR" && ./scripts/feeds install -a -p packages && ./scripts/feeds install -a -p luci)

echo "=== 2. Stage consolidated openwrt-overlay into $OPENWRT_DIR ==="
r15_base="target/linux/realtek/rtl960x/base-files"
# A public ROM identity, independent of OpenWrt's upstream snapshot string.
{
  printf '%s\n' 'author=tinyredphoenix'
  printf 'overlay_git=%s\n' "$(git -C "$repo_root" rev-parse HEAD)"
} > "$tmp_work/r15-build-info"
install -D -m 0644 "$tmp_work/r15-build-info" "$OPENWRT_DIR/$r15_base/etc/r15-build-info"

for rel in lib/upgrade/r15.sh lib/r15-log-common.sh etc/hotplug.d/net/99-r15-irq-affinity \
  etc/uci-defaults/95_r15-irq-affinity \
  lib/preinit/08_r15_preinit_failsafe lib/preinit/41_r15_preinit_cleanup lib/preinit/99_15_failsafe_logs; do
  install -D -m 0644 "$overlay_dir/$r15_base/$rel" "$OPENWRT_DIR/$r15_base/$rel"
done
for rel in etc/init.d/r15-irq-affinity etc/init.d/r15-logger etc/init.d/r15-crashlog etc/init.d/r15-led \
  usr/sbin/r15-logger usr/sbin/r15-led; do
  install -D -m 0755 "$overlay_dir/$r15_base/$rel" "$OPENWRT_DIR/$r15_base/$rel"
done
# Net creation can precede request_irq(); retry on the logical iface-up event.
install -D -m 0644 "$overlay_dir/$r15_base/etc/hotplug.d/net/99-r15-irq-affinity" \
  "$OPENWRT_DIR/$r15_base/etc/hotplug.d/iface/99-r15-irq-affinity"
cp "$overlay_dir/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts" \
   "$OPENWRT_DIR/target/linux/realtek/dts/"

for p in \
  "$overlay_dir/openwrt-target.patch" \
  "$script_dir/0001-net-ethernet-rtl960x_gmac-add-tx-csum-and-sg.patch" \
  "$script_dir/0002-realtek-dlink-r15-a1-g6-squashfs-sysupgrade.patch" \
  "$script_dir/0003-linux-firmware-add-rtl8192fu-firmware.patch"
do
  [ -r "$p" ] || { echo "Missing patch: $p" >&2; exit 1; }
  git -C "$OPENWRT_DIR" apply "$p"
done

mkdir -p "$OPENWRT_DIR/package/kernel/rtl8192fe/src"
cp "$overlay_dir/package/kernel/rtl8192fe/Makefile" "$OPENWRT_DIR/package/kernel/rtl8192fe/Makefile"
cp -R "$overlay_dir/rtl8192fe/". "$OPENWRT_DIR/package/kernel/rtl8192fe/src/"

mkdir -p "$OPENWRT_DIR/package/kernel/r15-efuse-nvmem/src"
cp "$overlay_dir/package/kernel/r15-efuse-nvmem/Makefile" "$OPENWRT_DIR/package/kernel/r15-efuse-nvmem/Makefile"
cp -R "$overlay_dir/efuse-nvmem/". "$OPENWRT_DIR/package/kernel/r15-efuse-nvmem/src/"

cp "$overlay_dir/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch" \
   "$overlay_dir/patches/901-wifi-rtw89-fw-convert-element-id-endianness-in-debug.patch" \
   "$OPENWRT_DIR/package/kernel/mac80211/patches/rtl/"

if [ "$PUBLIC_MODE" = squashfs ]; then
  cp -R "$overlay_dir/package/utils/r15-calibration" "$OPENWRT_DIR/package/utils/"
elif [ "$PUBLIC_MODE" = initramfs ]; then
  # This DTS variant is only compiled in the isolated RAM job. Avoid
  # hardwiring either bank as the root or auto-attaching flash on RAM boot.
  R15_DTS="$OPENWRT_DIR/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts"
  python3 - "$R15_DTS" <<'PYRAM'
import sys
from pathlib import Path
p = Path(sys.argv[1])
old = '"earlycon ubi.mtd=ubi_device ubi.block=0,ubi_r0 root=/dev/ubiblock0_2 oops=panic panic=3"'
assert p.read_text().count(old) == 1
p.write_text(p.read_text().replace(old, '"earlycon rdinit=/init oops=panic panic=3"'))
PYRAM
fi

echo "=== 3. Provision clean files/ (calibration & optional site extras) ==="
if [ -n "$EXTRA_FILES" ]; then
  mkdir -p "$OPENWRT_DIR/files"
  cp -R "$EXTRA_FILES/". "$OPENWRT_DIR/files/"
fi

if [ -n "$SSH_KEYS" ]; then
  mkdir -p "$OPENWRT_DIR/files/etc/dropbear"
  cp "$SSH_KEYS" "$OPENWRT_DIR/files/etc/dropbear/authorized_keys"
  chmod 0700 "$OPENWRT_DIR/files/etc/dropbear"
  chmod 0600 "$OPENWRT_DIR/files/etc/dropbear/authorized_keys"
fi

if [ "$ALLOW_UNCAL" -eq 0 ]; then
  install -D -m 0644 "$tmp_cal/r15-8852ae-efuse.bin" \
    "$OPENWRT_DIR/files/lib/firmware/rtw89/r15-8852ae-efuse.bin"
  install -D -m 0644 "$tmp_cal/r15-8192fe-cal.bin" \
    "$OPENWRT_DIR/files/lib/firmware/rtlwifi/r15-8192fe-cal.bin"
fi

if [ -d "$OPENWRT_DIR/files" ]; then
  chmod -R go-w "$OPENWRT_DIR/files"
fi
chmod -R go-w "$OPENWRT_DIR/target/linux/realtek/rtl960x/base-files"
if [ -n "$(find "$OPENWRT_DIR/package" "$OPENWRT_DIR/feeds" "$OPENWRT_DIR/target" -maxdepth 4 -perm -0002 ! -type l | head -n 1)" ]; then
  echo "Normalizing go-w permissions on OpenWrt package/feeds/target source checkouts..."
  chmod -R go-w "$OPENWRT_DIR/package" "$OPENWRT_DIR/feeds" "$OPENWRT_DIR/target"
fi

echo "=== 4. Generate clean .config from r15-g6-packages.config ==="
if [ "$PUBLIC_MODE" = initramfs ]; then
  cp "$script_dir/r15-public-initramfs.config" "$OPENWRT_DIR/.config"
else
  cp "$script_dir/r15-g6-packages.config" "$OPENWRT_DIR/.config"
  if [ "$PUBLIC_MODE" = squashfs ]; then
    printf '%s\n' CONFIG_PACKAGE_r15-calibration=y >> "$OPENWRT_DIR/.config"
  fi
fi
if [ "$USE_CCACHE" -eq 1 ]; then
  printf '%s\n' CONFIG_DEVEL=y CONFIG_CCACHE=y >> "$OPENWRT_DIR/.config"
fi
(cd "$OPENWRT_DIR" && make defconfig)
if [ "$USE_CCACHE" -eq 1 ]; then
  grep -qx CONFIG_CCACHE=y "$OPENWRT_DIR/.config" ||
    { echo "Resolved config dropped ccache" >&2; exit 1; }
fi

echo "=== 5. Clean/compile and build SquashFS sysupgrade image ==="
cd "$OPENWRT_DIR"
# Only host tools, downloads, and the cross-toolchain may be reused.
make -j"$JOBS" V=s

if [ "$PUBLIC_MODE" = initramfs ]; then
  initramfs="bin/targets/realtek/rtl960x/openwrt-realtek-rtl960x-dlink_r15-a1-initramfs-kernel.bin"
  python3 "$script_dir/r15_public_images.py" initramfs "$initramfs"
  python3 "$script_dir/r15_release_provenance.py" "$repo_root" > "$tmp_work/source-after.json"
  cmp "$tmp_work/source.json" "$tmp_work/source-after.json"
  install -m 0644 "$tmp_work/source.json" "${initramfs%.bin}.source.json"
  exit 0
fi

img="bin/targets/realtek/rtl960x/openwrt-realtek-rtl960x-dlink_r15-a1-squashfs-sysupgrade.bin"
manifest="bin/targets/realtek/rtl960x/openwrt-realtek-rtl960x-dlink_r15-a1.manifest"
prov="bin/targets/realtek/rtl960x/openwrt-realtek-rtl960x-dlink_r15-a1.provenance.txt"
[ -f "$img" ] || { echo "ERROR: expected image not built: $img" >&2; exit 1; }

if [ -d "$OPENWRT_DIR/staging_dir/target-mips_24kc_musl/root-realtek/usr/share/rpcd" ]; then
  bad_rpcd=$(find "$OPENWRT_DIR/staging_dir/target-mips_24kc_musl/root-realtek/usr/share/rpcd" -perm -0002 || true)
  [ -z "$bad_rpcd" ] || { echo "ERROR: world-writable rpcd files in staging root" >&2; exit 1; }
fi

echo "=== 6. Run offline verification on exact built image ==="
target_dir=${img%/*}
build_root=build_dir/target-mips_24kc_musl/linux-realtek_rtl960x
kernel_config="$build_root/linux-6.18.64/.config"
symvers="$build_root/linux-6.18.64/Module.symvers"
backports_config="$build_root/mac80211-regular/backports-7.2/.config"
set -- --image "$img" --config .config --manifest "$manifest" \
  --kernel-config "$kernel_config" --module-symvers "$symvers" \
  --unsquashfs "$OPENWRT_DIR/staging_dir/host/bin/unsquashfs4"
if [ "$ALLOW_UNCAL" -eq 1 ]; then
  set -- "$@" --allow-uncalibrated
else
  set -- "$@" --calibration-record "$tmp_cal/calibration.private.json"
fi
if [ "$PUBLIC_MODE" = squashfs ]; then
  set -- "$@" --public-generic
fi
sh "$script_dir/verify-release-image.sh" "$@"

echo "=== 7. Seal release and matching resolved inputs ==="
if [ "$ALLOW_DIRTY" -eq 1 ]; then
  python3 "$script_dir/r15_release_provenance.py" "$repo_root" --allow-dirty > "$tmp_work/source-after.json"
else
  python3 "$script_dir/r15_release_provenance.py" "$repo_root" > "$tmp_work/source-after.json"
fi
cmp "$tmp_work/source.json" "$tmp_work/source-after.json"
cp .config "$target_dir/r15-openwrt-resolved.config"
cp "$kernel_config" "$target_dir/r15-kernel-resolved.config"
cp "$backports_config" "$target_dir/r15-backports-resolved.config"
cp "$symvers" "$target_dir/r15-Module.symvers"
cp "$tmp_work/source.json" "$target_dir/r15-source-inventory.json"
python3 "$script_dir/r15_release_provenance.py" "$OPENWRT_DIR/files" --private > "$target_dir/r15-site-inputs-summary.json"
git diff --binary "$OPENWRT_REV" > "$target_dir/r15-openwrt-applied.diff"
toolchain_dir=staging_dir/toolchain-mips_24kc_gcc-15.3.0_musl/bin
{
  echo "openwrt_rev=$OPENWRT_REV"
  echo "packages_rev=$PACKAGES_REV"
  echo "luci_rev=$LUCI_REV"
  echo "overlay_git=$(git -C "$repo_root" rev-parse HEAD)"
  echo "author=tinyredphoenix"
  echo "allow_dirty=$ALLOW_DIRTY"
  echo "allow_uncalibrated=$ALLOW_UNCAL"
  echo "public_mode=$PUBLIC_MODE"
  echo "ccache=$USE_CCACHE"
  for tool in gcc as ld readelf; do
    sha256sum "$toolchain_dir/mips-openwrt-linux-musl-$tool" || exit 1
  done
  (
    cd "$target_dir"
    sha256sum "${img##*/}" "${manifest##*/}" config.buildinfo feeds.buildinfo profiles.json \
      r15-openwrt-resolved.config r15-kernel-resolved.config r15-backports-resolved.config \
      r15-Module.symvers r15-source-inventory.json r15-openwrt-applied.diff r15-site-inputs-summary.json
  )
} > "$tmp_work/provenance.txt"
if [ "$ALLOW_UNCAL" -eq 0 ]; then
  (cd "$OPENWRT_DIR/files/lib/firmware" &&
    cmp "$tmp_cal/r15-8852ae-efuse.bin" rtw89/r15-8852ae-efuse.bin &&
    cmp "$tmp_cal/r15-8192fe-cal.bin" rtlwifi/r15-8192fe-cal.bin)
  python3 "$repo_root/stage2-cal/prepare_r15_calibration.py" seal \
    --staging "$tmp_cal" --image "$img" --output "${prov%.provenance.txt}.calibration.private.json"
fi
install -m 0644 "$tmp_work/provenance.txt" "$prov"
cat "$prov"
echo "RELEASE BUILD & OFFLINE VERIFICATION COMPLETE"
