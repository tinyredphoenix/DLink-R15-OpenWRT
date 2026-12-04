#!/bin/sh
# Shared single-uplink policy; caller supplies a live or staged UCI command.
r15_wds_fail() { printf 'WDS topology: %s\n' "$*" >&2; return 1; }

r15_wds_validate() (
  set -f
  network=$("$@" -X show network) &&
    wireless=$("$@" -X show wireless) || { r15_wds_fail "cannot read config"; return 1; }
  bridge=$(printf '%s\n' "$network" |
    sed -n "s/^network\.\([A-Za-z0-9_]*\)\.name='br-lan'$/\1/p")
  case "$bridge" in ''|*[!a-zA-Z0-9_]*) r15_wds_fail "expected one br-lan device"; return 1 ;; esac
  [ "$("$@" -q get "network.$bridge.type")" = bridge ] &&
    [ "$("$@" -q get network.lan.device)" = br-lan ] ||
    { r15_wds_fail "expected LAN bound to br-lan"; return 1; }
  ports=$("$@" -q get "network.$bridge.ports") || return 1
  seen=' '
  for port in $ports; do
    case "$port" in
      lan1|lan2|lan3) ;;
      *) r15_wds_fail "unexpected bridge port $port"; return 1 ;;
    esac
    case "$seen" in *" $port "*) r15_wds_fail "duplicate bridge port $port"; return 1 ;; esac
    seen="$seen$port "
  done
  for port in lan1 lan2 lan3; do
    case "$seen" in *" $port "*) ;; *) r15_wds_fail "missing bridge port $port"; return 1 ;; esac
  done
  for vlan in $(printf '%s\n' "$network" |
    sed -n 's/^network\.\([A-Za-z0-9_]*\)=bridge-vlan$/\1/p'); do
    parent=$("$@" -q get "network.$vlan.device" || :)
    if [ "$parent" = br-lan ] || [ "$parent" = "$bridge" ]; then
      r15_wds_fail "br-lan bridge VLANs are outside the single-uplink profile"
      return 1
    fi
  done
  [ "$("$@" -q get wireless.wwan_wds)" = wifi-iface ] &&
    [ "$("$@" -q get wireless.wwan_wds.mode)" = sta ] &&
    [ "$("$@" -q get wireless.wwan_wds.wds)" = 1 ] &&
    [ "$("$@" -q get wireless.wwan_wds.network)" = lan ] &&
    [ "$("$@" -q get wireless.wwan_wds.disabled || printf 0)" = 0 ] ||
    { r15_wds_fail "expected enabled wwan_wds station with 4addr on LAN"; return 1; }
  radio=$("$@" -q get wireless.wwan_wds.device) || return 1
  case "$radio" in ''|*[!a-zA-Z0-9_]*) r15_wds_fail "invalid WDS radio"; return 1 ;; esac
  [ "$("$@" -q get "wireless.$radio.band")" = 5g ] &&
    [ "$("$@" -q get "wireless.$radio.disabled" || printf 0)" = 0 ] ||
    { r15_wds_fail "expected enabled 5 GHz WDS radio"; return 1; }
  for vif in $(printf '%s\n' "$wireless" |
    sed -n 's/^wireless\.\([A-Za-z0-9_]*\)=wifi-iface$/\1/p'); do
    [ "$vif" != wwan_wds ] || continue
    [ "$("$@" -q get "wireless.$vif.disabled" || printf 0)" != 1 ] || continue
    networks=$("$@" -q get "wireless.$vif.network" || :)
    case " $networks " in *" lan "*) ;; *) continue ;; esac
    mode=$("$@" -q get "wireless.$vif.mode" || :)
    wds=$("$@" -q get "wireless.$vif.wds" || printf 0)
    [ "$mode" = ap ] && [ "$wds" = 0 ] ||
      { r15_wds_fail "additional bridge-capable wireless interface $vif"; return 1; }
  done
  printf '%s\n' "$radio"
)
