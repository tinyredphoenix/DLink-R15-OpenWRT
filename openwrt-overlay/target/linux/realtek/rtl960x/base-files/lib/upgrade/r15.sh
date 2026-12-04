#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# D-Link R15 A1: update the existing Bank-0 volume layout without formatting UBI.
# Sourced by BusyBox ash; local variables and pipefail are ash extensions.
# shellcheck disable=SC3040,SC3043

r15_upgrade_error() {
	printf 'R15 sysupgrade: %s\n' "$*" >&2
	return 1
}

r15_uint() {
	case "$1" in
		''|*[!0-9]*) return 1 ;;
	esac
}

r15_tar_members() (
	set -o pipefail || return 1
	LC_ALL=C tar -tvf "$1" | awk '
		$1 ~ /^d/ && ($NF == "sysupgrade-dlink_r15-a1/" ||
		              $NF == "sysupgrade-dlink_r15-a1") { dirs++; next }
		$1 ~ /^-/ && ($NF == "sysupgrade-dlink_r15-a1/CONTROL" ||
		              $NF == "sysupgrade-dlink_r15-a1/kernel" ||
		              $NF == "sysupgrade-dlink_r15-a1/root") { count[$NF]++; next }
		{ bad = 1 }
		END {
			if (bad || dirs > 1 || count["sysupgrade-dlink_r15-a1/CONTROL"] != 1 ||
			    count["sysupgrade-dlink_r15-a1/kernel"] != 1 ||
			    count["sysupgrade-dlink_r15-a1/root"] != 1)
				exit 1
		}'
)

r15_tar_member() {
	tar -xOf "$1" "sysupgrade-dlink_r15-a1/$2"
}

r15_member_size() (
	set -o pipefail || return 1
	r15_tar_member "$1" "$2" | wc -c | awk '{print $1}'
)

r15_member_magic() (
	set -o pipefail || return 1
	# Drain after the header so tar's real exit status is not masked by SIGPIPE.
	r15_tar_member "$1" "$2" | { dd bs=4 count=1 2>/dev/null && cat >/dev/null; } |
		hexdump -v -e '4/1 "%02x"'
)

r15_member_sha256() (
	set -o pipefail || return 1
	r15_tar_member "$1" "$2" | sha256sum | awk '{print $1}'
)

r15_file_sha256() (
	set -o pipefail || return 1
	sha256sum < "$1" | awk '{print $1}'
)

# This is the read-only validator used by sysupgrade -T and again in stage2.
# Positional format on stdout: kernel_bytes root_bytes. No flash operation here.
r15_image_sizes() {
	local image="$1" len control_len control klen rlen

	[ -f "$image" ] && [ -r "$image" ] || { r15_upgrade_error "image is not a readable file"; return 1; }
	len="$(wc -c < "$image" | awk '{print $1}')"
	r15_uint "$len" && [ "$len" -le 134217728 ] ||
		{ r15_upgrade_error "image exceeds NAND capacity"; return 1; }
	# This is an uncompressed sysupgrade tar produced by append-metadata. The
	# regular OpenWrt validator separately checks device metadata/signature policy.
	fwtool -i /dev/null "$image" ||
		{ r15_upgrade_error "missing or invalid OpenWrt image metadata"; return 1; }
	r15_tar_members "$image" ||
		{ r15_upgrade_error "unexpected archive layout; expected a D-Link R15 A1 sysupgrade image"; return 1; }
	control_len="$(r15_member_size "$image" CONTROL)" || return 1
	r15_uint "$control_len" && [ "$control_len" -le 256 ] ||
		{ r15_upgrade_error "unexpected CONTROL size"; return 1; }
	control="$(r15_tar_member "$image" CONTROL)" || return 1
	[ "$control" = "BOARD=dlink_r15-a1" ] ||
		{ r15_upgrade_error "incorrect CONTROL board"; return 1; }
	klen="$(r15_member_size "$image" kernel)" && rlen="$(r15_member_size "$image" root)" || return 1
	r15_uint "$klen" && r15_uint "$rlen" &&
		[ "$klen" -gt 64 ] && [ "$klen" -le 6291456 ] && [ "$rlen" -ge 96 ] &&
		[ "$(r15_member_magic "$image" kernel)" = 27051956 ] &&
		[ "$(r15_member_magic "$image" root)" = 68737173 ] ||
		{ r15_upgrade_error "invalid uImage or SquashFS payload"; return 1; }
	printf '%s %s\n' "$klen" "$rlen"
}

dlink_r15_a1_check_image() {
	r15_image_sizes "$1" >/dev/null
}

r15_ubi_read() {
	cat "/sys/class/ubi/$1/$2"
}

r15_ubi_volume_exists() {
	[ -d "/sys/class/ubi/$1" ]
}

r15_devnode() {
	printf '/dev/%s\n' "$1"
}

r15_volume_mounted() {
	grep -qE "^(/dev/$1|${1%_*}:$2)[[:space:]]" /proc/mounts
}

r15_existing_bank() {
	local ubi="$1" slot name actual vol id bytes pair

	for pair in 0:rootfs_data 1:ubi_k0 2:ubi_r0; do
		slot="${pair%%:*}"
		name="${pair#*:}"
		vol="$(nand_find_volume "$ubi" "$name")"
		if r15_ubi_volume_exists "${ubi}_$slot"; then
			actual="$(r15_ubi_read "${ubi}_$slot" name)" || return 1
			[ "$actual" = "$name" ] && [ "$vol" = "${ubi}_$slot" ] || return 1
		else
			[ -z "$vol" ] || return 1
		fi
	done
	# Inspect the OEM slots, never write to them. This does not prove fallback.
	for name in ubi_k1 ubi_r1; do
		vol="$(nand_find_volume "$ubi" "$name")"
		id="${vol#"$ubi"_}"
		[ "$vol" != "$id" ] && r15_uint "$id" && [ "$id" -gt 2 ] ||
			return 1
		bytes="$(r15_ubi_read "$vol" data_bytes)" || return 1
		[ "$(r15_ubi_read "$vol" corrupted)" = 0 ] &&
			[ "$(r15_ubi_read "$vol" upd_marker)" = 0 ] &&
			r15_uint "$bytes" && [ "$bytes" -gt 0 ] || return 1
	done
}

r15_space_available() {
	local ubi="$1" klen="$2" rlen="$3" leb avail reclaim=0 name vol reserved

	leb="$(r15_ubi_read "$ubi" eraseblock_size)" &&
		avail="$(r15_ubi_read "$ubi" avail_eraseblocks)" || return 1
	r15_uint "$leb" && r15_uint "$avail" && [ "$leb" -gt 0 ] || return 1
	for name in ubi_k0 ubi_r0 rootfs_data; do
		vol="$(nand_find_volume "$ubi" "$name")"
		[ -n "$vol" ] || continue
		reserved="$(r15_ubi_read "$vol" reserved_ebs)" &&
			r15_uint "$reserved" || return 1
		reclaim=$((reclaim + reserved))
	done
	[ $((avail + reclaim)) -ge $(((klen + leb - 1) / leb + (rlen + leb - 1) / leb + 16)) ]
}

r15_write_member() (
	set -o pipefail || return 1
	r15_tar_member "$1" "$2" | ubiupdatevol "$(r15_devnode "$3")" -s "$4" -
)

r15_verify_member() (
	set -o pipefail || return 1
	local vol="$1" len="$2" expected="$3" bytes actual

	bytes="$(r15_ubi_read "$vol" data_bytes)" &&
		r15_uint "$bytes" && [ "$bytes" -ge "$len" ] &&
		[ "$(r15_ubi_read "$vol" type)" = dynamic ] &&
		[ "$(r15_ubi_read "$vol" corrupted)" = 0 ] &&
		[ "$(r15_ubi_read "$vol" upd_marker)" = 0 ] || return 1

	# A dynamic volume reports reserved capacity, not bytes written.
	# Match the SHA-256 of exactly the expected prefix, never the padded volume.
	actual="$(head -c "$len" "$(r15_devnode "$vol")" | sha256sum | awk '{print $1}')" ||
		return 1
	[ "$actual" = "$expected" ]
)

r15_backup_path() {
	printf '/tmp/sysupgrade.tgz\n'
}

r15_in_failsafe() {
	[ "${FAILSAFE:-}" = true ] || [ -e /tmp/.failsafe ]
}

r15_restore_backup() {
	local vol="$1" backup="$2" expected="$3" dir status=0

	dir="$(mktemp -d /tmp/r15-restore.XXXXXXXX)" || return 1
	if ! mount -t ubifs "$(r15_devnode "$vol")" "$dir"; then
		rmdir "$dir"
		return 1
	fi
	# Keep the source archive in RAM; never move it off /tmp on a failed copy.
	cp "$backup" "$dir/sysupgrade.tgz" && sync &&
		[ "$(r15_file_sha256 "$dir/sysupgrade.tgz")" = "$expected" ] || status=1
	umount "$dir" || return 1
	rmdir "$dir" || return 1
	return "$status"
}

dlink_r15_a1_do_upgrade() {
	local image="$1" sizes klen rlen ksha rsha backup backup_sha expected_backup
	local mtd ubi name vol commit tryactive

	sizes="$(r15_image_sizes "$image")" || return 1
	klen="${sizes% *}"
	rlen="${sizes#* }"
	ksha="$(r15_member_sha256 "$image" kernel)" &&
		rsha="$(r15_member_sha256 "$image" root)" ||
		{ r15_upgrade_error "cannot hash input payloads"; return 1; }

	# procd passes the requested backup as UPGRADE_BACKUP. Failsafe upgrade
	# bypasses this procd RPC; refuse that entry point until it is qualified.
	! r15_in_failsafe ||
		{ r15_upgrade_error "upgrading from failsafe is not supported"; return 1; }
	expected_backup="$(r15_backup_path)"
	backup="${UPGRADE_BACKUP:-}"
	if [ -n "$backup" ]; then
		[ "$backup" = "$expected_backup" ] && [ -s "$backup" ] &&
			gzip -t "$backup" && tar -tzf "$backup" >/dev/null &&
			backup_sha="$(r15_file_sha256 "$backup")" ||
			{ r15_upgrade_error "requested configuration backup is missing or invalid"; return 1; }
	elif [ -e "$expected_backup" ]; then
		r15_upgrade_error "found a backup without a matching preservation request"
		return 1
	fi

	mtd="$(find_mtd_index ubi_device)"
	r15_uint "$mtd" || { r15_upgrade_error "missing ubi_device MTD"; return 1; }
	ubi="$(nand_find_ubi ubi_device)"
	if [ -z "$ubi" ]; then
		ubiattach -m "$mtd" || { r15_upgrade_error "cannot attach UBI"; return 1; }
		ubi="$(nand_find_ubi ubi_device)"
	fi
	[ "$ubi" = ubi0 ] && [ "$(r15_ubi_read "$ubi" mtd_num)" = "$mtd" ] &&
		r15_existing_bank "$ubi" && r15_space_available "$ubi" "$klen" "$rlen" ||
		{ r15_upgrade_error "unexpected UBI layout, OEM bank state or available space"; return 1; }
	commit="$(fw_printenv -n sw_commit)" && tryactive="$(fw_printenv -n sw_tryactive)" ||
		{ r15_upgrade_error "cannot read the boot selector"; return 1; }
	case "$commit:$tryactive" in
		[01]:[012]) ;;
		*) r15_upgrade_error "unexpected boot selector state"; return 1 ;;
	esac
	if [ "$commit" = 0 ]; then
		printf '%s\n' 'R15 sysupgrade: Bank 0 is committed; OEM fallback is not automatic.' >&2
	fi

	for name in ubi_k0 ubi_r0 rootfs_data; do
		vol="$(nand_find_volume "$ubi" "$name")"
		[ -n "$vol" ] || continue
		nand_remove_ubiblock "$vol" ||
			{ r15_upgrade_error "cannot detach $name"; return 1; }
		if r15_volume_mounted "$vol" "$name"; then
			umount "$(r15_devnode "$vol")" 2>/dev/null || umount "$ubi:$name" ||
				{ r15_upgrade_error "cannot unmount $name"; return 1; }
		fi
	done

	# Irreversible boundary: rollback cannot restore the old Bank 0 after erase.
	for name in ubi_k0 ubi_r0 rootfs_data; do
		vol="$(nand_find_volume "$ubi" "$name")"
		[ -n "$vol" ] || continue
		ubirmvol "$(r15_devnode "$ubi")" -N "$name" ||
			{ r15_upgrade_error "cannot remove $name"; return 1; }
	done
	ubimkvol "$(r15_devnode "$ubi")" -n 1 -N ubi_k0 -t dynamic -s "$klen" &&
		ubimkvol "$(r15_devnode "$ubi")" -n 2 -N ubi_r0 -t dynamic -s "$rlen" &&
		ubimkvol "$(r15_devnode "$ubi")" -n 0 -N rootfs_data -t dynamic -m &&
		[ "$(r15_ubi_read ubi0_1 name)" = ubi_k0 ] &&
		[ "$(r15_ubi_read ubi0_2 name)" = ubi_r0 ] &&
		[ "$(r15_ubi_read ubi0_0 name)" = rootfs_data ] ||
		{ r15_upgrade_error "cannot create or identify Bank-0 volumes"; return 1; }

	r15_write_member "$image" kernel ubi0_1 "$klen" &&
		r15_verify_member ubi0_1 "$klen" "$ksha" ||
		{ r15_upgrade_error "kernel write or readback failed"; return 1; }
	r15_write_member "$image" root ubi0_2 "$rlen" &&
		r15_verify_member ubi0_2 "$rlen" "$rsha" ||
		{ r15_upgrade_error "rootfs write or readback failed"; return 1; }
	if [ -n "$backup" ]; then
		r15_restore_backup ubi0_0 "$backup" "$backup_sha" ||
			{ r15_upgrade_error "configuration restore failed"; return 1; }
	fi
	sync && fw_setenv sw_tryactive 0 &&
		[ "$(fw_printenv -n sw_tryactive)" = 0 ] &&
		[ "$(fw_printenv -n sw_commit)" = "$commit" ] ||
		{ r15_upgrade_error "selector write or readback failed"; return 1; }
	printf '%s\n' 'R15 sysupgrade: Bank-0 payloads and selector verified.'
}
