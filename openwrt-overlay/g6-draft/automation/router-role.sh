#!/bin/sh
# Shared PPPoE VLAN contract; caller supplies a live or staged UCI command.
r15_pppoe_vlan_device() (
  name=$("$@" -q get network.wan_vlan.name) || return 1
  vid=$("$@" -q get network.wan_vlan.vid) || return 1
  case "$vid" in ''|0*|*[!0-9]*) return 1 ;; esac
  [ "${#vid}" -le 4 ] && [ "$vid" -le 4094 ] &&
    [ "$name" = "wan.$vid" ] &&
    [ "$("$@" -q get network.wan_vlan)" = device ] &&
    [ "$("$@" -q get network.wan_vlan.type)" = 8021q ] &&
    [ "$("$@" -q get network.wan_vlan.ifname)" = wan ] &&
    [ "$("$@" -q get network.wan.device)" = "$name" ] &&
    [ "$("$@" -q get network.wan.proto)" = pppoe ] &&
    [ "$("$@" -q get network.wan6.device)" = @wan ] &&
    [ "$("$@" -q get network.wan6.proto)" = dhcpv6 ] || return 1
  printf '%s\n' "$name"
)
