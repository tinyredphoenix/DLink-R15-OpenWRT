#!/bin/sh
# Read-only live verification for a configured R15 role.
set -eu
[ "$#" -eq 1 ] || { echo "Usage: $0 PROFILE" >&2; exit 2; }
role=$1
fail=0
check() {
  key=$1 expected=$2
  actual=$(uci -q get "$key" 2>/dev/null || true)
  if [ "$actual" = "$expected" ]; then printf 'PASS %s=%s\n' "$key" "$actual";
  else printf 'FAIL %s expected=%s got=%s\n' "$key" "$expected" "${actual:-<unset>}"; fail=1; fi
}
for tool in uci ubus jsonfilter; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing $tool; run on OpenWrt" >&2; exit 2; }
done
script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
iface_up() {
  iface_status=$(ubus call "network.interface.$1" status) || return 1
  [ "$(printf '%s\n' "$iface_status" | jsonfilter -e '@.up')" = true ]
}
check_wds_runtime() {
  # shellcheck disable=SC1090,SC1091
  . "$script_dir/wds-role.sh"
  radio=$(r15_wds_validate uci) || return 1
  command -v iw >/dev/null 2>&1 || { echo "Missing iw" >&2; return 1; }
  wireless=$(ubus call network.wireless status) || return 1
  ifname=$(printf '%s\n' "$wireless" |
    jsonfilter -e "@.$radio.interfaces[@.section=\"wwan_wds\"].ifname") || return 1
  case "$ifname" in ''|*[!a-zA-Z0-9_.-]*) r15_wds_fail "could not resolve one backhaul interface"; return 1 ;; esac
  [ -e "/sys/class/net/br-lan/brif/$ifname" ] ||
    { r15_wds_fail "$ifname is not in br-lan"; return 1; }
  iw dev "$ifname" info | grep -Eq '^[[:space:]]*4addr:[[:space:]]+on$' &&
    iw dev "$ifname" link | grep -q '^Connected to ' ||
    { r15_wds_fail "backhaul is not associated in 4addr mode"; return 1; }
  for member in /sys/class/net/br-lan/brif/wan /sys/class/net/br-lan/brif/wan.*; do
    if [ -e "$member" ]; then r15_wds_fail "a wired WAN interface is in br-lan"; return 1; fi
  done
  echo "PASS single associated WDS backhaul in br-lan"
}
case "$role" in
  router-dhcp-ipv6) check network.wan.proto dhcp; check network.wan6.proto dhcpv6; check network.lan.ip6assign 60 ;;
  router-static-ipv6) check network.wan.proto static;  check network.wan6.proto dhcpv6 ;;
  router-pppoe-ipv6) check network.wan.proto pppoe; check network.wan6.proto dhcpv6 ;;
  router-vlan-pppoe-ipv6)
    # shellcheck disable=SC1090,SC1091
    . "$script_dir/router-role.sh"
    if wan_vlan=$(r15_pppoe_vlan_device uci); then
      [ -e "/sys/class/net/$wan_vlan/lower_wan" ] ||
        { echo "FAIL $wan_vlan has no live lower WAN device" >&2; fail=1; }
    else
      echo "FAIL tagged PPPoE WAN contract (require wan.VID over wan, with @wan IPv6 alias)" >&2
      fail=1
    fi ;;
  bridged-ap|wired-repeater) check network.lan.proto dhcp; check dhcp.lan.ignore 1; test -d /sys/class/net/br-lan/bridge || fail=1; check dhcp.lan.ra disabled; check dhcp.lan.dhcpv6 disabled ;;
  wireless-repeater-wds)
    check network.lan.proto dhcp
    check dhcp.lan.ignore 1
    check dhcp.lan.ra disabled
    check dhcp.lan.dhcpv6 disabled
    check dhcp.lan.ndp disabled
    check_wds_runtime || fail=1 ;;
  *) echo "Unknown profile: $role" >&2; exit 2 ;;
esac
for port in lan1 lan2 lan3; do
  [ -e "/sys/class/net/br-lan/brif/$port" ] || { echo "FAIL br-lan missing $port" >&2; fail=1; }
done
iface_up lan || { echo "FAIL LAN management interface is not up" >&2; fail=1; }
case "$role" in
  router-*)
    for member in /sys/class/net/br-lan/brif/wan /sys/class/net/br-lan/brif/wan.*; do
      [ ! -e "$member" ] || { echo "FAIL a WAN device is bridged into LAN" >&2; fail=1; }
    done
    for iface in wan wan6; do
      iface_up "$iface" || { echo "FAIL $iface interface is not up" >&2; fail=1; }
    done ;;
  bridged-ap|wired-repeater)
    [ -e /sys/class/net/br-lan/brif/wan ] || { echo "FAIL wired role missing WAN bridge port" >&2; fail=1; } ;;
  wireless-repeater-wds) : ;; # WDS runtime check deliberately requires no WAN member.
esac
if [ "$fail" -eq 0 ]; then
  echo "Role configuration and link-state checks passed; forwarding is not tested."
fi
exit "$fail"
