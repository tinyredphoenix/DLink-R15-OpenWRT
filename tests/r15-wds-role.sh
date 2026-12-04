#!/bin/sh
# Topology policy test with synthetic UCI data, no router or host UCI access.
set -eu
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
# shellcheck disable=SC1090,SC1091
. "$repo/openwrt-overlay/g6-draft/automation/wds-role.sh"

mock_uci() {
  case "$*" in
    '-X show network')
      echo "network.cfg0100=device"
      echo "network.cfg0100.name='br-lan'"
      [ "$scenario" != bridge_vlan ] || echo "network.cfg0200=bridge-vlan"
      ;;
    '-X show wireless')
      printf 'wireless.wwan_wds=wifi-iface\nwireless.cfg1234=wifi-iface\n'
      ;;
    '-q get network.cfg0100.type') echo bridge ;;
    '-q get network.cfg0200.device') echo br-lan ;;
    '-q get network.lan.device') echo br-lan ;;
    '-q get network.cfg0100.ports')
      case "$scenario" in
        wan) echo 'lan1 lan2 lan3 wan' ;;
        wan_vlan) echo 'lan1 lan2 lan3 wan.35' ;;
        missing) echo 'lan1 lan2' ;;
        duplicate) echo 'lan1 lan2 lan3 lan2' ;;
        *) echo 'lan3 lan1 lan2' ;;
      esac
      ;;
    '-q get wireless.wwan_wds') echo wifi-iface ;;
    '-q get wireless.wwan_wds.mode') echo sta ;;
    '-q get wireless.wwan_wds.network') echo lan ;;
    '-q get wireless.wwan_wds.wds')
      if [ "$scenario" = no_4addr ]; then echo 0; else echo 1; fi ;;
    '-q get wireless.wwan_wds.device') echo radio4 ;;
    '-q get wireless.radio4.band')
      if [ "$scenario" = wrong_band ]; then echo 2g; else echo 5g; fi ;;
    '-q get wireless.cfg1234.disabled')
      if [ "$scenario" = disabled_sta ]; then echo 1; else echo 0; fi ;;
    '-q get wireless.cfg1234.network')
      if [ "$scenario" = unrelated_sta ]; then echo guest; else echo 'guest lan'; fi ;;
    '-q get wireless.cfg1234.mode')
      case "$scenario" in other_sta|disabled_sta|unrelated_sta) echo sta ;;
        other_mesh) echo mesh ;; *) echo ap ;; esac ;;
    '-q get wireless.cfg1234.wds')
      if [ "$scenario" = wds_ap ]; then echo 1; else echo 0; fi ;;
    *) return 1 ;;
  esac
}

for scenario in safe disabled_sta unrelated_sta; do
  [ "$(r15_wds_validate mock_uci)" = radio4 ] || exit 1
done
for scenario in wan wan_vlan missing duplicate bridge_vlan no_4addr wrong_band other_sta other_mesh wds_ap; do
  if r15_wds_validate mock_uci >/dev/null 2>&1; then
    echo "Unsafe topology accepted: $scenario" >&2
    exit 1
  fi
done
echo 'WDS host fixtures passed (WAN and VLAN exclusion, one uplink, and band).'
