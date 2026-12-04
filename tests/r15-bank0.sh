#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# No privileged or hardware operations: UBI, devices, mount and env are stubs.
# The sourced upgrade code calls these stubs indirectly.
# shellcheck disable=SC2317
set -eu

repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
# shellcheck source=/dev/null
source "$repo/openwrt-overlay/target/linux/realtek/rtl960x/base-files/lib/upgrade/r15.sh"
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
trace="$t/trace"
image="$t/image.tar"
case_name=
UPGRADE_BACKUP=

fail() { printf '%s\n' "$*" >&2; exit 1; }
mark() { printf '%s\n' "$*" >> "$trace"; }
present() { grep -Fxq "$1" "$trace" || fail "Missing trace event: $1"; }
absent() { if grep -Fq "$1" "$trace"; then fail "Unexpected trace: $1"; fi; }

mkdir -p "$t/input/sysupgrade-dlink_r15-a1" "$t/vol"
{
  printf '\047\005\031\126'
  head -c 1024 /dev/zero
} > "$t/input/sysupgrade-dlink_r15-a1/kernel"
{
  printf 'hsqs'
  head -c 1024 /dev/zero
} > "$t/input/sysupgrade-dlink_r15-a1/root"
printf 'BOARD=dlink_r15-a1\n' > "$t/input/sysupgrade-dlink_r15-a1/CONTROL"
tar -cf "$image" -C "$t/input" sysupgrade-dlink_r15-a1

fwtool() { [ "$case_name" != bad_metadata ] && [ "$1 $2" = '-i /dev/null' ] && [ -r "$3" ]; }
r15_backup_path() { printf '%s\n' "$t/sysupgrade.tgz"; }
r15_in_failsafe() { [ "$case_name" = failsafe ]; }
overlay_exists() {
  [ "$case_name" != stock_geometry ] || grep -Fxq 'create rootfs_data' "$trace"
}
r15_ubi_volume_exists() {
  case "$1" in
    ubi0_0) overlay_exists;;
    ubi0_[12]) return 0;;
    *) return 1;;
  esac
}
r15_devnode() { printf '%s/vol/%s\n' "$t" "$1"; }
find_mtd_index() { [ "$1" = ubi_device ] && printf '5\n'; }
nand_find_ubi() { [ "$1" = ubi_device ] && printf 'ubi0\n'; }
ubiattach() { fail "unexpected attach"; }
nand_find_volume() {
  [ "$1" = ubi0 ] || fail "wrong UBI device"
  case "$2" in
    rootfs_data) if overlay_exists; then printf 'ubi0_0\n'; fi;;
    ubi_k0) printf 'ubi0_1\n';;
    ubi_r0) printf 'ubi0_2\n';;
    ubi_k1) printf 'ubi0_3\n';;
    ubi_r1) printf 'ubi0_4\n';;
    *) fail "unexpected volume: $2";;
  esac
}
r15_ubi_read() {
  case "$1:$2" in
    ubi0:mtd_num) printf '5\n';;
    ubi0:eraseblock_size) printf '126976\n';;
    ubi0:avail_eraseblocks)
      case "$case_name" in
        stock_geometry) printf '32\n';;
        short_space) printf '0\n';;
        *) printf '100\n';;
      esac
      ;;
    ubi0_0:name) overlay_exists && printf 'rootfs_data\n';;
    ubi0_1:name) [ "$case_name" != unreadable_slot ] && printf 'ubi_k0\n';;
    ubi0_2:name) printf 'ubi_r0\n';;
    ubi0_0:reserved_ebs) overlay_exists && printf '1\n';;
    ubi0_1:reserved_ebs) [ "$case_name" = stock_geometry ] && printf '83\n' || printf '1\n';;
    ubi0_2:reserved_ebs) [ "$case_name" = stock_geometry ] && printf '290\n' || printf '1\n';;
    ubi0_1:type|ubi0_2:type) printf 'dynamic\n';;
    *:data_bytes) printf '126976\n';;
    ubi0_4:upd_marker) [ "$case_name" != oem_dirty ] && printf '0\n' || printf '1\n';;
    ubi0_1:upd_marker) [ "$case_name" != write_marker ] && printf '0\n' || printf '1\n';;
    *:corrupted|*:upd_marker) printf '0\n';;
    *) fail "unexpected sysfs read: $1/$2";;
  esac
}
nand_remove_ubiblock() { mark "detach $1"; }
r15_volume_mounted() { [ "$case_name" = unmount_failure ] && [ "$1" = ubi0_0 ]; }
ubirmvol() {
  [ "$1" = "$t/vol/ubi0" ] && [ "$2" = -N ] || fail "wrong remove device"
  case "$3" in ubi_k0|ubi_r0|rootfs_data) ;; *) fail "OEM/remove boundary crossed";; esac
  mark "remove $3"
}
ubimkvol() {
  [ "$1" = "$t/vol/ubi0" ] && [ "$2" = -n ] &&
    [ "$4" = -N ] && [ "$6" = -t ] && [ "$7" = dynamic ] || fail "wrong volume create"
  case "$3:$5" in 1:ubi_k0|2:ubi_r0|0:rootfs_data) ;; *) fail "OEM/create boundary crossed";; esac
  mark "create $5"
}
ubiupdatevol() {
  case "$1" in "$t"/vol/ubi0_[12]) ;; *) fail "OEM/write boundary crossed";; esac
  [ "$2" = -s ] && [ "$3" = 1028 ] && [ "$4" = - ] || fail "unexpected write arguments"
  mark "write ${1##*/}"
  if [ "$case_name" = write_failure ]; then
    cat >/dev/null
    return 1
  fi
  if [ "$case_name" = readback_short ]; then
    head -c 16 > "$1"
    cat >/dev/null
    return 0
  fi
  cat > "$1"
  if [ "$case_name" = readback_mismatch ] && [ "${1##*/}" = ubi0_1 ]; then
    printf 'x' | dd of="$1" bs=1 conv=notrunc 2>/dev/null
  fi
  # Model a dynamic UBI character device's full readable LEB capacity.
  head -c "$((126976 - 1028))" /dev/zero >> "$1"
}
fw_printenv() {
  [ "$1" = -n ] || fail "unexpected env read"
  case "$2" in
    sw_commit) [ "$case_name" = invalid_selector ] && printf 'invalid\n' || printf '0\n';;
    sw_tryactive) cat "$t/selector";;
    *) fail "unexpected env key";;
  esac
}
fw_setenv() {
  [ "$1 $2" = 'sw_tryactive 0' ] || fail "unexpected env write"
  mark selector
  [ "$case_name" != env_write_failure ] || return 1
  if [ "$case_name" != env_readback_failure ]; then printf '0\n' > "$t/selector"; fi
}
mount() {
  [ "$1 $2" = '-t ubifs' ] && [ "$3" = "$t/vol/ubi0_0" ] || fail "wrong backup mount"
  mark backup_mount
  [ "$case_name" != backup_mount_failure ]
}
umount() {
  [ "$case_name" != unmount_failure ] || return 1
  case "$1" in
    /tmp/r15-restore.*)
      [ -s "$1/sysupgrade.tgz" ] || fail "no saved configuration"
      cmp "$1/sysupgrade.tgz" "$UPGRADE_BACKUP"
      rm -f "$1/sysupgrade.tgz"
      mark backup_saved
      ;;
    *) fail "unexpected unmount";;
  esac
}
sync() { :; }

reset() {
  : > "$trace"
  printf '2\n' > "$t/selector"
  rm -f "$t/sysupgrade.tgz"
  UPGRADE_BACKUP=
  case_name="$1"
}
run() { dlink_r15_a1_do_upgrade "$image" > "$t/output" 2> "$t/errors"; }
success() { run || { cat "$t/errors" >&2; fail "expected success: $case_name"; }; }
rejected() {
  if run; then fail "expected rejection: $case_name"; fi
  if grep -Fq 'payloads and selector verified' "$t/output"; then
    fail "failure was reported as success: $case_name"
  fi
}

reset preflight
dlink_r15_a1_check_image "$image" || fail "valid read-only preflight failed"
[ ! -s "$trace" ] || fail "preflight changed state"
reset bad_metadata
rejected
absent 'detach '
absent 'remove '
reset failsafe
rejected
absent 'remove '
reset backup_missing
UPGRADE_BACKUP="$t/sysupgrade.tgz"
rejected
absent 'remove '
reset backup_invalid
UPGRADE_BACKUP="$t/sysupgrade.tgz"
printf 'not a backup\n' > "$UPGRADE_BACKUP"
rejected
absent 'remove '
reset short_space
rejected
absent 'remove '
reset oem_dirty
rejected
absent 'remove '
reset unreadable_slot
rejected
absent 'remove '
reset invalid_selector
rejected
absent 'remove '
reset unmount_failure
rejected
present 'detach ubi0_0'
absent 'remove '
for state in write_failure readback_mismatch readback_short write_marker; do
  reset "$state"
  rejected
  present 'write ubi0_1'
  absent 'write ubi0_2'
  absent selector
done
reset clean
success
present 'write ubi0_1'
present 'write ubi0_2'
present selector
absent backup_mount
# A stock-volume layout has no OpenWrt overlay until this write creates it.
reset stock_geometry
r15_existing_bank ubi0 || fail 'stock layout rejected'
r15_space_available ubi0 3500884 6029316 || fail 'stock layout capacity rejected'
[ ! -s "$trace" ] || fail 'stock preflight changed state'
success
absent 'detach ubi0_0'
absent 'remove rootfs_data'
present 'create rootfs_data'
present 'write ubi0_1'
present 'write ubi0_2'
present selector
absent backup_mount
[ "$(cat "$t/selector")" = 0 ] || fail 'stock install did not verify next Bank-0 selection'
reset preserve
UPGRADE_BACKUP="$t/sysupgrade.tgz"
tar -czf "$UPGRADE_BACKUP" -C "$t/input" sysupgrade-dlink_r15-a1/CONTROL
success
present backup_saved
present selector
[ -s "$UPGRADE_BACKUP" ] || fail "backup was moved"
[ "$(tail -n 2 "$trace")" = "$(printf 'backup_saved\nselector')" ] || fail "selector ordered before restore"
reset backup_mount_failure
UPGRADE_BACKUP="$t/sysupgrade.tgz"
tar -czf "$UPGRADE_BACKUP" -C "$t/input" sysupgrade-dlink_r15-a1/CONTROL
rejected
present backup_mount
absent selector
for state in env_write_failure env_readback_failure; do
  reset "$state"
  rejected
  present selector
  grep -Fq 'selector write or readback failed' "$t/errors" || fail "selector failure not reported"
done
printf '%s\n' 'Bank-0 host fixtures passed (read-only preflight, erase boundary, dynamic readback, preservation and selector).'
