#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec "$here/../verify-network-role.sh" "router-vlan-pppoe-ipv6"
