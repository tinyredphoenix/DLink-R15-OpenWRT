#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ "$#" -eq 0 ]; then
  exec "$here/../apply-role-profile.sh" "router-vlan-pppoe-ipv6" "--dry-run"
fi
exec "$here/../apply-role-profile.sh" "router-vlan-pppoe-ipv6" "$@"
