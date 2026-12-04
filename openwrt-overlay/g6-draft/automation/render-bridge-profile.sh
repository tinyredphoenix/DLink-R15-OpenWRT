#!/bin/sh
# Replace only the template device selector on the command's left side.
set -eu
[ "$#" -eq 2 ] || exit 2
case "$1" in ''|*[!a-zA-Z0-9_]*) exit 2 ;; esac
awk -v bridge="$1" '
  /^(set|delete|add_list) network[.]@device\[0\]([.=]|$)/ {
    sub(/ network[.]@device\[0\]/, " network." bridge)
  }
  { print }
' "$2"
