#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Check the current overlay against a disposable, pinned OpenWrt source tree.
set -eu
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
overlay="$repo/openwrt-overlay"
pin=$(sed -n 's/^OPENWRT_REV="\([a-f0-9]\{40\}\)"$/\1/p' "$overlay/g6-draft/build-release.sh")
[ "${#pin}" -eq 40 ]
tree=$(mktemp -d)
trap 'rm -rf "$tree"' EXIT
trap 'exit 1' HUP INT TERM
git init -q "$tree"
git -C "$tree" fetch --quiet --depth=1 --no-tags https://github.com/openwrt/openwrt.git "$pin"
git -C "$tree" checkout --quiet --detach FETCH_HEAD
[ "$(git -C "$tree" rev-parse HEAD)" = "$pin" ]
for patch in "$overlay/openwrt-target.patch" "$overlay"/g6-draft/000[123]-*.patch; do
	case "$patch" in
	*/0002-*)
		dts=target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts
		cp "$overlay/$dts" "$tree/$dts"
		;;
	esac
	git -C "$tree" apply --check "$patch"
	git -C "$tree" apply "$patch"
done
printf 'Four ordered overlay patches apply to pinned OpenWrt %s.\n' "$pin"
