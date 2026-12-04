#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Host-only tools from the source commits selected by pinned OpenWrt.
set -eu
[ "$#" -eq 1 ] && [ -d "$1" ] || { printf 'Usage: %s EMPTY_OUTPUT_DIR\n' "$0" >&2; exit 2; }
out=$(CDPATH='' cd -- "$1" && pwd -P)
[ ! -e "$out/uci" ] && [ ! -e "$out/jsonfilter" ] || exit 2
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM

checkout() {
	root="$tmp/$1"
	git init -q "$root"
	git -C "$root" fetch --quiet --depth=1 --no-tags "https://github.com/openwrt/$1.git" "$2"
	git -C "$root" checkout --quiet --detach FETCH_HEAD
	[ "$(git -C "$root" rev-parse HEAD)" = "$2" ]
}
checkout uci 66127cd76c5d0bd46d5a90302cc6110f53a4e2f8
checkout jsonpath b9034210bd331749673416c6bf389cccd4e23610
checkout libubox 184418767364cacbab01525b533a8717d5e117e1
(
	cd "$tmp/uci"
	sed 's/^#cmakedefine .*/\/\* inactive build option \*\//' uci_config.h.in > uci_config.h
	cc -DUCI_PREFIX='"/usr/local"' -std=gnu99 -I. \
		cli.c libuci.c file.c util.c delta.c parse.c -o "$out/uci"
)
(
	cd "$tmp/jsonpath"
	cc -w -std=gnu17 -o contrib/lemon contrib/lemon.c
	./contrib/lemon parser.y
	json_inc=${JSON_C_INCLUDE:-$(pkg-config --variable=includedir json-c)/json-c}
	json_lib=${JSON_C_LIBDIR:-$(pkg-config --variable=libdir json-c)}
	[ -f "$json_inc/json.h" ] && [ -d "$json_lib" ]
	cc -D_GNU_SOURCE -DJSONC -std=gnu99 -I"$tmp" -I"$json_inc" \
		main.c ast.c lexer.c parser.c matcher.c "$tmp/libubox/utils.c" \
		-L"$json_lib" -ljson-c -o "$out/jsonfilter"
)
