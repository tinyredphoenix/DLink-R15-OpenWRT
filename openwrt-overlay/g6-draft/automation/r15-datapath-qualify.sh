#!/bin/sh
# Run on the flashed R15 only. Keep output private: dmesg can contain station details.
set -eu
umask 077
LC_ALL=C
export LC_ALL

script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$script_dir/r15-qualify-common.sh"
: "${OUT_DIR:=/tmp/r15-qualify-$(date -u +%Y%m%dT%H%M%SZ)}"
: "${RELOAD_COUNT:=3}"
: "${CHANNELS_2G:=1 6 11}"
sys=/sys
boot_id_file=/proc/sys/kernel/random/boot_id
board_file=/tmp/sysinfo/board_name
state_dir=/var/run/r15-role

usage() {
  cat >&2 <<'USAGE'
Usage: r15-datapath-qualify.sh [--check] [--radio24-cycle [--ht40]] [--bench] [--all]
  --check          Check exact PCI/PHY bindings, firmware files, 2.4 GHz calibration and AER
  --radio24-cycle  Warm-reload rtl8192fe and cycle 2.4 GHz channels at HT20
  --ht40           Also try channel 6 at HT40+ and HT40- with normal coexistence policy
  --bench          Measure configured iperf3 peers from the router (not forwarded traffic)
  --all            Run --check, --radio24-cycle and --bench
USAGE
  exit 2
}

check=0
cycle=0
ht40=0
bench=0
[ "$#" -gt 0 ] || usage
for arg do
  case "$arg" in
    --check) check=1 ;;
    --radio24-cycle) cycle=1 ;;
    --ht40) ht40=1 ;;
    --bench) bench=1 ;;
    --all) check=1; cycle=1; bench=1 ;;
    *) usage ;;
  esac
done
[ "$ht40" -eq 0 ] || [ "$cycle" -eq 1 ] || usage
if [ "$cycle" -eq 1 ]; then
  case "$RELOAD_COUNT" in [1-9]|10) ;; *) usage ;; esac
  channels=$(qual_channels "$CHANNELS_2G") || usage
fi
[ "$(id -u)" -eq 0 ] && [ "$(cat "$board_file")" = dlink,r15-a1 ] ||
  { echo "Run as root on dlink,r15-a1." >&2; exit 1; }
mkdir -m 700 -- "$OUT_DIR" || exit 1

log() {
  stamp=$(date -u +%FT%TZ) || return 1
  printf '[%s] %s\n' "$stamp" "$*" >>"$OUT_DIR/qualify.log" || return 1
  printf '[%s] %s\n' "$stamp" "$*"
}
die() {
  log "FAIL: $*" >&2 || printf 'FAIL: %s\n' "$*" >&2
  exit 1
}
need() {
  for tool do command -v "$tool" >/dev/null 2>&1 || die "Missing $tool"; done
}

need uci ubus jsonfilter readlink iw awk
r2=$(qual_radio 2g) || die "Expected exactly one mac80211 2g radio"
r5=$(qual_radio 5g) || die "Expected exactly one mac80211 5g radio"
pci2=$(qual_pci "$sys" "$r2" 0x818c rtl8192fe) || die "2g UCI path does not uniquely bind rtl8192fe"
pci5=$(qual_pci "$sys" "$r5" 0x8852 rtw89_8852ae) || die "5g UCI path does not uniquely bind rtw89_8852ae"
phy2=$(qual_phy "$pci2") || die "Missing or ambiguous 2g PHY"
phy5=$(qual_phy "$pci5") || die "Missing or ambiguous 5g PHY"

snapshot_aer() {
  [ "$(qual_pci "$sys" "$r2" 0x818c rtl8192fe)" = "$pci2" ] &&
    [ "$(qual_pci "$sys" "$r5" 0x8852 rtw89_8852ae)" = "$pci5" ] ||
    die "PCI binding changed before AER snapshot"
  qual_aer_snapshot "$1" "$pci2" "$pci5" || die "Incomplete AER evidence from the two radio PCI endpoints"
}
check_aer_delta() {
  snapshot_aer "$2"
  qual_aer_equal "$1" "$2" >>"$OUT_DIR/qualify.log" || die "AER evidence changed; inspect qualify.log"
}
wireless() {
  ubus -t 5 call network.wireless "$1" "{\"device\":\"$2\"}" 9>&-
}
radio_state() (
  snapshot=$(wireless status "$1") || exit 1
  up=$(printf '%s\n' "$snapshot" | jsonfilter -e "@.$1.up") || exit 1
  pending=$(printf '%s\n' "$snapshot" | jsonfilter -e "@.$1.pending") || exit 1
  case "$up:$pending" in true:false|false:false|true:true|false:true) printf '%s\n' "$up:$pending";; *) exit 1;; esac
)
await_radio() (
  i=0
  while [ "$i" -lt 15 ]; do
    [ "$(radio_state "$1")" = "$2:false" ] && exit 0
    i=$((i + 1))
    sleep 1 || exit 1
  done
  exit 1
)
get_phy2() (
  endpoint=$(qual_pci "$sys" "$r2" 0x818c rtl8192fe) || exit 1
  [ "$endpoint" = "$pci2" ] && qual_phy "$endpoint"
)
runtime_config24() (
  snapshot=$(wireless status "$r2") || exit 1
  # UCI exports may include keys; retain only channel and mode in memory.
  for field in channel htmode; do
    if value=$(printf '%s\n' "$snapshot" | jsonfilter -e "@.$r2.config.$field"); then :
    else [ "$?" -eq 1 ] || exit 1
    fi
    printf '%s=%s\n' "$field" "$value"
  done
)
radio_ifnames() (
  snapshot=$(wireless status "$1") || exit 1
  printf '%s\n' "$snapshot" | jsonfilter -e "@.$1.interfaces[*].ifname"
)
radio_ap_only() (
  set -f
  snapshot=$(wireless status "$1") || exit 1
  modes=$(printf '%s\n' "$snapshot" | jsonfilter -e "@.$1.interfaces[*].config.mode") || exit 1
  set -- $modes
  [ "$#" -gt 0 ] || exit 1
  for mode do [ "$mode" = ap ] || exit 1; done
)
phy_channels24() (
  phy=$(get_phy2) || exit 1
  names=$(radio_ifnames "$r2") || exit 1
  iw_state=$(iw dev) || exit 1
  printf '%s\n' "$iw_state" | qual_phy_channels "$phy" "$names"
)
confirm_channels24() {
  phy_channels24 >"$1" || die "Not all live $r2 interfaces reported channels on its verified PHY"
  [ "$(wc -l <"$1")" -eq "$before_vifs" ] || die "Active 2g interface count changed"
}
bounded() { timeout -k 3 20 "$@" 9>&-; }
reload_config() { ubus -t 10 call network reload 9>&-; }

if [ "$check" -eq 1 ]; then
  need ethtool
  snapshot_aer "$OUT_DIR/aer-initial.txt"
  uname -a >"$OUT_DIR/uname.txt"
  cat /etc/openwrt_release >"$OUT_DIR/openwrt_release.txt"
  cat /proc/interrupts >"$OUT_DIR/interrupts.txt"
  ethtool -k eth0 >"$OUT_DIR/eth0-features.txt"
  printf '2g %s %s %s\n5g %s %s %s\n' "$r2" "$pci2" "$phy2" "$r5" "$pci5" "$phy5" >"$OUT_DIR/radio-bindings.txt"
  for file in /lib/firmware/rtw89/r15-8852ae-efuse.bin /lib/firmware/rtlwifi/r15-8192fe-cal.bin /lib/firmware/rtlwifi/rtl8192fufw.bin; do
    [ -s "$file" ] || die "Missing firmware input: $file"
  done
  # Do not store calibration bytes/tables, MACs, SSIDs or raw netifd configuration.
  grep -E '^cal_loaded: 1([[:space:]]|$)' "$sys/kernel/debug/ieee80211/$phy2/rtl8192fe/cal" \
    >"$OUT_DIR/rtl8192fe-cal-status.txt" || die "Exact 2g PHY does not report cal_loaded=1"
  log "PASS baseline: driver binding, firmware presence, 2.4 GHz cal_loaded and readable AER"
fi

# A network reload is needed to ingest staged channel/mode changes. Warm
# reloads use only the radio-specific netifd calls, not the global wifi up.
restore_radio24() {
  restore_ok=1
  if [ "$staged" -eq 1 ]; then
    if changes=$(uci changes wireless); then
      for option in channel htmode; do
        key="wireless.$r2.$option"
        if printf '%s\n' "$changes" | awk -v key="$key=" 'index($0,key)==1 { found=1 } END { exit !found }'; then
          uci revert "$key" || restore_ok=0
        fi
      done
    else
      restore_ok=0
    fi
    changes=$(uci changes) || restore_ok=0
    if [ -n "$changes" ]; then
      log "Unexpected pending UCI changes; not reloading them"
      restore_ok=0
    elif [ "$restore_ok" -eq 1 ]; then
      reload_config || restore_ok=0
    fi
  fi
  if ! get_phy2 >/dev/null; then
    [ -d "$sys/module/rtl8192fe" ] || bounded modprobe rtl8192fe || restore_ok=0
  fi
  if get_phy2 >/dev/null; then
    wireless up "$r2" && await_radio "$r2" true || restore_ok=0
  else
    restore_ok=0
  fi
  [ "$(runtime_config24)" = "$before_config" ] || restore_ok=0
  if restored=$(phy_channels24); then
    [ "$(printf '%s\n' "$restored" | wc -l)" -eq "$before_vifs" ] || restore_ok=0
  else
    restore_ok=0
  fi
  [ "$restore_ok" -eq 1 ]
}
on_cycle_exit() {
  rc=$1
  trap - 0
  # Make cleanup non-reentrant when a terminal sends more than one signal.
  trap '' HUP INT TERM
  if [ "$restore_needed" -eq 1 ]; then
    if restore_radio24 >&8 2>&1; then
      log "Restored radio configuration and runtime state after interruption/failure" || :
    else
      log "FAIL: radio restoration incomplete; inspect restore.log from local management" >&2 || :
      rc=1
    fi
  fi
  exit "$rc"
}

run_channel() {
  ch=$1 ht=$2
  freq=$((2407 + ch * 5))
  case "$ht" in
    HT20) width=20; center=$freq ;;
    HT40+) width=40; center=$((freq + 10)) ;;
    HT40-) width=40; center=$((freq - 10)) ;;
    *) return 1 ;;
  esac
  phy2=$(get_phy2) || die "Lost verified 2g PHY before channel change"
  log "Try $r2 ($phy2) channel $ch $ht"
  staged=1
  uci set "wireless.$r2.channel=$ch" || die "Could not stage channel"
  uci set "wireless.$r2.htmode=$ht" || die "Could not stage HT mode"
  wireless down "$r2" && await_radio "$r2" false || die "Could not stop $r2"
  reload_config && wireless up "$r2" && await_radio "$r2" true || die "Could not restart $r2"
  result="$OUT_DIR/channel-$ch-$ht.txt"
  confirm_channels24 "$result"
  qual_channel_matches "$result" "$ch" "$freq" "$width" "$center" ||
    die "$phy2 did not report requested channel/width (including normal regulatory/coexistence limits)"
}

if [ "$cycle" -eq 1 ]; then
  need flock timeout modprobe rmmod dmesg
  [ ! -L "$state_dir" ] || die "Unsafe role state path"
  [ -d "$state_dir" ] || mkdir -m 700 "$state_dir" || [ -d "$state_dir" ] || die "Cannot create role state path"
  exec 9>>"$state_dir/lock"
  flock -n 9 || die "A role or qualification operation holds the lock"
  [ ! -e "$state_dir/active" ] || die "Resolve the active role transaction first"
  changes=$(uci changes) || die "Could not inspect pending UCI"
  [ -z "$changes" ] || die "Resolve pending UCI before cycling the radio"
  [ "$(radio_state "$r2")" = true:false ] || die "2g radio must be up and settled"
  phy2=$(get_phy2) || die "2g binding changed during preflight"
  radio_ap_only "$r2" && phy_channels24 >"$OUT_DIR/channel-before.txt" || die "2g channel cycling requires active AP-only interfaces on its verified PHY"
  before_vifs=$(wc -l <"$OUT_DIR/channel-before.txt")
  noscan=$(uci -q get "wireless.$r2.noscan" || :)
  [ "$ht40" -eq 0 ] || case "$noscan" in ''|0|false|no|off) : ;; *) die "Disable noscan before the HT40 lane" ;; esac
  before_config=$(runtime_config24) || die "Could not read baseline 2g config"
  boot_id=$(cat "$boot_id_file") && [ -n "$boot_id" ] || die "Missing boot identity"
  dmesg >"$OUT_DIR/dmesg-before-radio24.txt" && [ -s "$OUT_DIR/dmesg-before-radio24.txt" ] || die "Missing dmesg baseline"
  snapshot_aer "$OUT_DIR/aer-before-radio24.txt"

  # Hold the cleanup log open before mutating; a lost pathname must not skip restore.
  exec 8>"$OUT_DIR/restore.log"
  staged=0
  restore_needed=1
  trap 'on_cycle_exit "$?"' 0
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM

  i=1
  while [ "$i" -le "$RELOAD_COUNT" ]; do
    log "Warm reload $i/$RELOAD_COUNT"
    get_phy2 >/dev/null || die "2g binding changed before warm reload"
    wireless down "$r2" && await_radio "$r2" false || die "Could not stop $r2"
    bounded rmmod rtl8192fe && [ ! -d "$sys/module/rtl8192fe" ] || die "Could not unload rtl8192fe"
    bounded modprobe rtl8192fe || die "Could not load rtl8192fe"
    phy2=$(get_phy2) || die "rtl8192fe did not rebind to its original PCI endpoint"
    wireless up "$r2" && await_radio "$r2" true || die "Could not bring up $r2 on $phy2"
    confirm_channels24 "$OUT_DIR/warm-$i-channels.txt"
    i=$((i + 1))
  done
  for ch in $channels; do run_channel "$ch" HT20; done
  if [ "$ht40" -eq 1 ]; then
    run_channel 6 HT40+
    run_channel 6 HT40-
  fi

  restore_radio24 >&8 2>&1 || die "Radio restore failed; retrying cleanup (see restore.log)"
  restore_needed=0
  trap - 0 HUP INT TERM
  sleep 2
  [ "$(cat "$boot_id_file")" = "$boot_id" ] || die "Boot changed during the radio cycle"
  dmesg >"$OUT_DIR/dmesg-after-radio24.txt" || die "Could not read dmesg"
  qual_dmesg_delta "$OUT_DIR/dmesg-before-radio24.txt" "$OUT_DIR/dmesg-after-radio24.txt" >"$OUT_DIR/dmesg-radio24-delta.txt" ||
    die "dmesg ring changed or wrapped; no reliable before/after comparison"
  if grep -Eqi 'Oops|BUG:|WARNING: CPU:|Kernel panic|AER:|TXBD readback mismatch|drain timeout' "$OUT_DIR/dmesg-radio24-delta.txt"; then
    die "Kernel error signature during radio cycle"
  fi
  check_aer_delta "$OUT_DIR/aer-before-radio24.txt" "$OUT_DIR/aer-after-radio24.txt"
  exec 8>&- 9>&-
  log "PASS 2.4 GHz warm reload, channel checks, restoration and AER comparison"
fi

if [ "$bench" -eq 1 ]; then
  log "=== Router-endpoint benchmark (not forwarding evidence) ==="
  if [ -n "${WIFI_HOST:-}" ]; then snapshot_aer "$OUT_DIR/aer-before-endpoint.txt"; fi
  OUT_DIR="$OUT_DIR/bench-endpoint" sh "$script_dir/g6-benchmark.sh" --endpoint
  if [ -n "${WIFI_HOST:-}" ]; then
    check_aer_delta "$OUT_DIR/aer-before-endpoint.txt" "$OUT_DIR/aer-after-endpoint.txt"
  fi
fi
log "Selected qualification lanes finished: $OUT_DIR"
