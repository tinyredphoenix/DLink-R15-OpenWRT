# SPDX-License-Identifier: GPL-2.0-only

R15_RAM=/tmp/r15-logs
R15_FLASH=/etc/crashlogs
R15_MOUNTS=/proc/mounts
R15_UBI=/sys/class/ubi
R15_PSTORE=/sys/fs/pstore
R15_ARCHIVE_MAX_KB=1024
R15_FREE_RESERVE_KB=4096
umask 077

r15_error() {
	printf 'r15 diagnostics: %s\n' "$*" >&2
}

r15_private_dir() {
	[ -d "$1" ] || mkdir -m 0700 "$1" 2>/dev/null || [ -d "$1" ] || return 1
	[ ! -L "$1" ] && [ "$(stat -c '%u:%a' "$1")" = '0:700' ]
}

r15_ram_ready() {
	if ! r15_private_dir "$R15_RAM"; then
		r15_error "not a private root-owned log directory: $R15_RAM"
		return 1
	fi
}

r15_persistent_overlay() {
	local source ubi_name
	source=$(awk '
		function opt(options, value) { return index("," options ",", "," value ",") }
		$2 == "/overlay" {
			overlay++
			if ($3 == "ubifs" && opt($4, "rw")) source = $1
		}
		$2 == "/" {
			root++
			if ($3 == "overlay" && opt($4, "rw") &&
			    opt($4, "upperdir=/overlay/upper")) rwroot++
		}
		$2 == "/etc" || $2 == "/etc/crashlogs" { overmounted++ }
		END {
			if (overlay != 1 || root != 1 || rwroot != 1 || overmounted ||
			    source !~ /^\/dev\/ubi[0-9]+_[0-9]+$/) exit 1
			print source
		}
	' "$R15_MOUNTS") || return 1
	ubi_name=$(cat "$R15_UBI/${source##*/}/name") || return 1
	[ "$ubi_name" = rootfs_data ]
}

r15_require_pstore() {
	# Do not mount over another filesystem or treat an empty directory as pstore.
	local state
	state=$(awk '
		$2 == "/sys/fs/pstore" { n++; if ($3 == "pstore" && $1 == "pstore") ok++ }
		END { if (n == 0) print "absent"; else if (n == 1 && ok == 1) print "pstore"; else exit 1 }
	' "$R15_MOUNTS") || return 1
	if [ "$state" = absent ]; then
		mount -t pstore pstore "$R15_PSTORE" || return 1
	fi
	awk '$2 == "/sys/fs/pstore" { n++; if ($1 == "pstore" && $3 == "pstore") ok++ }
	     END { exit !(n == 1 && ok == 1) }' "$R15_MOUNTS"
}

r15_prune_archives() {
	local kind="$1" limit="$2" old
	# Both generations use timestamp-first names; prefer keeping the new
	# archive even if the wall clock stepped backwards this boot.
	set -- "$R15_FLASH/$kind"-*/
	[ -d "$1" ] || return 0
	[ "$#" -gt "$limit" ] || return 0
	for old do
		[ "$old" = "${r15_destination:-}/" ] && continue
		[ -d "$old" ] && [ ! -L "${old%/}" ] && rm -rf -- "${old%/}" &&
			[ ! -e "${old%/}" ] || return 1
		limit=$((limit + 1))
		[ "$#" -gt "$limit" ] || break
	done
}

# Call only with the shared flash lock held. This function never prunes a
# successfully bound pstore record; only already published disk archives.
r15_new_archive() {
	local kind="$1" limit="$2" free orphan
	r15_persistent_overlay || { r15_error 'persistent R15 UBIFS overlay not writable'; return 1; }
	r15_private_dir "$R15_FLASH" ||
		{ r15_error "not a private root-owned archive directory: $R15_FLASH"; return 1; }
	for orphan in "$R15_FLASH"/.r15-stage.*; do
		[ -d "$orphan" ] || continue
		[ ! -L "$orphan" ] && rm -rf -- "$orphan" || return 1
	done
	r15_prune_archives "$kind" "$limit" ||
		{ r15_error "could not restore $kind archive retention"; return 1; }
	free=$(df -Pk "$R15_FLASH") || return 1
	free=$(printf '%s\n' "$free" | awk 'NR == 2 && $4 ~ /^[0-9]+$/ { print $4 }')
	[ "${free:-0}" -ge "$((R15_FREE_RESERVE_KB + R15_ARCHIVE_MAX_KB))" ] ||
		{ r15_error "insufficient flash space (available=${free:-0} KiB)"; return 1; }
	r15_stage=$(mktemp -d "$R15_FLASH/.r15-stage.XXXXXX") || return 1
	# This trap only owns this invocation's unpublished staging directory.
	trap '[ -z "$r15_stage" ] || rm -rf -- "$r15_stage"' EXIT
	trap 'exit 1' HUP INT TERM
}

r15_publish_archive() {
	local kind="$1" limit="$2" ts size
	ts=$(date +%Y%m%d-%H%M%S) || return 1
	size=$(du -sk "$r15_stage") || return 1
	size=${size%%[!0-9]*}
	[ -n "$size" ] && [ "$size" -le "$R15_ARCHIVE_MAX_KB" ] ||
		{ r15_error 'archive exceeds flash budget'; return 1; }
	r15_destination="$R15_FLASH/$kind-$ts-${r15_stage##*.}"
	[ ! -e "$r15_destination" ] && [ ! -L "$r15_destination" ] || return 1
	sync && mv -- "$r15_stage" "$r15_destination" || return 1
	r15_stage=
	sync || { r15_error "durability not confirmed: $r15_destination"; return 1; }
	r15_prune_archives "$kind" "$limit" ||
		{ r15_error "saved $r15_destination, but retention failed"; return 1; }
	sync || { r15_error "retention durability not confirmed: $r15_destination"; return 1; }
	printf '%s\n' "$r15_destination"
}
