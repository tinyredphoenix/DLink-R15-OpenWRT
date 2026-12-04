#!/bin/sh
# Router endpoint measurements or explicit client-side forwarding measurements.
set -eu
umask 077
export LC_ALL=C
: "${OUT_DIR:=/tmp/r15-g6-bench-$(date -u +%Y%m%dT%H%M%SZ)}"
: "${DURATION:=30}"
: "${PARALLEL:=1}"
: "${UDP_RATE:=100M}"
: "${PORT:=5201}"
: "${WG_IFACE:=wg0}"
: "${IFACES:=eth0 lan1 lan2 lan3 wan}"

usage() {
  cat >&2 <<'USAGE'
Usage: g6-benchmark.sh [--endpoint|--forwarding]
  --endpoint    Run on R15. Set HOST, SOURCE and IFACE for each selected lane:
                LAN_*, WAN_*, WIFI_*, or WG_* (WG_IFACE defaults to wg0).
                WG also requires WG_PEER (the expected public key).
  --forwarding  Run on the traffic client, not on R15.
                Set PEER_HOST (server), PEER_SOURCE, PEER_IFACE, R15_GATEWAY.
Use numeric IP addresses, a newly created run directory, and an explicitly
placed iperf3 server. Neither mode proves SQM, offload or acceptance thresholds.
USAGE
  exit 2
}

case "$#:${1:---endpoint}" in
  0:--endpoint|1:--endpoint) mode=endpoint ;;
  1:--forwarding) mode=forwarding ;;
  *) usage ;;
esac
[ -z "${PING_HOST:-}" ] || { echo "PING_HOST no longer selects a latency lane; see the SQM evidence runbook." >&2; exit 2; }

uint() {
  case "$1" in ''|0*|*[!0-9]*) return 1 ;; esac
  [ "${#1}" -le 5 ] && [ "$1" -le "$2" ]
}
iface_name() {
  case "$1" in ''|-*|*[!A-Za-z0-9_.-]*) return 1 ;; esac
  [ "${#1}" -le 15 ]
}
ip_literal() {
  case "$1" in ''|*[!0-9a-fA-F.:]*) return 1 ;; esac
  case "$1" in *.*|*:*) ;; *) return 1 ;; esac
}
uint "$DURATION" 300 && uint "$PARALLEL" 8 && uint "$PORT" 65535 || usage
case "$UDP_RATE" in
  *[KMG]) rate=${UDP_RATE%?} ;;
  *) rate=$UDP_RATE ;;
esac
uint "$rate" 10000 || usage
die() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
for tool in ip iperf3 jsonfilter timeout awk; do command -v "$tool" >/dev/null || die "Missing $tool"; done

route_check() (
  dst=$1 src=$2 iface=$3 gateway=$4
  case "$dst" in *:*) family=-6 ;; *) family=-4 ;; esac
  route=$(ip "$family" -o route get "$dst" from "$src") || exit 1
  printf '%s\n' "$route" | awk -v dev="$iface" -v gw="$gateway" '
    NR!=1 { bad=1 }
    { destination=$1 }
    $1 ~ /^(local|broadcast|multicast|unreachable|prohibit|blackhole|throw|nat|anycast)$/ { bad=1 }
    {
      for (i=1;i<NF;i++) {
        if ($i=="dev") { devices++; if ($(i+1)!=dev) bad=1 }
        if ($i=="via") { gateways++; if ($(i+1)!=gw && gw!="") bad=1 }
        if ($i=="from") { sources++; from=$(i+1) }
        if ($i=="via") via=$(i+1)
      }
    }
    # The kernel performs the explicit source lookup; its printout may
    # canonicalize an IPv6 source differently from the operator input.
    END {
      if (bad || devices!=1 || sources!=1 || gateways>1 || (gw!="" && gateways!=1)) exit 1
      printf "%s from %s dev %s via %s\n", destination, from, dev, via
    }
  '
)
pick_lane() {
  case "$1" in
    lan) host=${LAN_HOST:-}; source=${LAN_SOURCE:-}; iface=${LAN_IFACE:-} ;;
    wan) host=${WAN_HOST:-}; source=${WAN_SOURCE:-}; iface=${WAN_IFACE:-} ;;
    wifi) host=${WIFI_HOST:-}; source=${WIFI_SOURCE:-}; iface=${WIFI_IFACE:-} ;;
    wg) host=${WG_HOST:-}; source=${WG_SOURCE:-}; iface=$WG_IFACE ;;
    peer) host=${PEER_HOST:-}; source=${PEER_SOURCE:-}; iface=${PEER_IFACE:-} ;;
    *) die "Unknown lane" ;;
  esac
}
wg_counters() (
  counters=$(wg show "$WG_IFACE" transfer) || exit 1
  # Save just the selected peer's counters, not a full list of peers.
  printf '%s\n' "$counters" | awk -v peer="$WG_PEER" '
    $1==peer {
      seen++
      if (NF!=3 || $2 !~ /^(0|[1-9][0-9]*)$/ || $3 !~ /^(0|[1-9][0-9]*)$/) bad=1
      print $2, $3
    }
    END { exit (bad || seen!=1) }
  '
)
wg_growth() {
  awk '
    function grows(b,a) {
      return length(a)>length(b) || (length(a)==length(b) && ("v" a)>("v" b))
    }
    NR==1 { rx=$1; tx=$2 }
    NR==2 && grows(rx,$1) && grows(tx,$2) { both=1 }
    END { exit (NR!=2 || !both) }
  ' "$1" "$2"
}
run_iperf() (
  lane=$1 direction=$2 proto=$3
  base="$OUT_DIR/$lane-$proto-$direction"
  route_check "$host" "$source" "$iface" "$gateway" >"$base.route-before" ||
    die "$lane route changed before $proto/$direction"
  if [ "$lane" = wg ]; then wg_counters >"$base.wg-before" || die "Expected WG peer missing"; fi
  set -- -J -c "$host" -B "$source" -p "$PORT" -P "$PARALLEL" -t "$DURATION"
  if [ "$direction" = reverse ]; then set -- "$@" -R; fi
  if [ "$proto" = udp ]; then set -- "$@" -u -b "$UDP_RATE"; fi
  timeout -k 3 "$((DURATION + 15))" iperf3 "$@" >"$base.json" 2>"$base.stderr" ||
    die "$lane iperf3 $proto/$direction failed (see $base.*)"
  bytes=$(jsonfilter -i "$base.json" -e '@.end.sum_received.bytes') ||
    die "$lane $proto/$direction has no receiver summary"
  case "$bytes" in ''|0*|*[!0-9]*) die "$lane $proto/$direction received no verified payload" ;; esac
  route_check "$host" "$source" "$iface" "$gateway" >"$base.route-after" ||
    die "$lane route changed after $proto/$direction"
  cmp -s "$base.route-before" "$base.route-after" ||
    die "$lane route evidence changed during $proto/$direction"
  if [ "$lane" = wg ]; then
    wg_counters >"$base.wg-after" && wg_growth "$base.wg-before" "$base.wg-after" ||
      die "Expected WG peer RX and TX did not both increase"
  fi
  printf '%s %s %s measured receiver_bytes=%s\n' "$lane" "$proto" "$direction" "$bytes" >>"$OUT_DIR/results.txt"
)

gateway=
lanes=
used_interfaces=" "
if [ "$mode" = forwarding ]; then
  potential=peer
  gateway=${R15_GATEWAY:-}
  ip_literal "$gateway" || usage
else
  potential='lan wan wifi wg'
fi
for lane in $potential; do
  pick_lane "$lane"
  if [ -z "$host" ]; then
    [ "$mode" = endpoint ] || usage
    continue
  fi
  ip_literal "$host" && ip_literal "$source" && iface_name "$iface" && [ "$host" != "$source" ] ||
    die "Invalid $lane host/source/interface"
  [ "$host" != "$gateway" ] || die "Forwarding server must not be R15 gateway"
  # LAN and WAN endpoint lanes must not share an interface.
  if [ "$lane" = lan ] || [ "$lane" = wan ]; then
    case "$used_interfaces" in *" $iface "*) die "LAN and WAN share one routed interface" ;; esac
    used_interfaces="$used_interfaces$iface "
  fi
  route_check "$host" "$source" "$iface" "$gateway" >/dev/null || die "$lane route does not match requested path"
  if [ "$lane" = wg ]; then
    : "${WG_PEER:=}"
    case "$WG_PEER" in *=) key=${WG_PEER%=} ;; *) die "Supply WG_PEER public key" ;; esac
    case "$key" in *[!A-Za-z0-9+/]*) die "Invalid WG_PEER" ;; esac
    [ "${#key}" -eq 43 ] || die "Invalid WG_PEER"
    command -v wg >/dev/null && wg_counters >/dev/null || die "Expected WG peer missing"
  fi
  lanes="$lanes$lane "
done
[ -n "$lanes" ] || die "No endpoint measurements selected"
mkdir -m 700 -- "$OUT_DIR" || exit 1
printf 'mode=%s\n' "$mode" >"$OUT_DIR/results.txt"
printf 'status=incomplete\n' >"$OUT_DIR/status.txt"
# The plan is reported explicitly; an unconfigured interface is not a pass.
for lane in $potential; do
  case " $lanes" in *" $lane "*) printf '%s selected\n' "$lane" ;; *) printf '%s not-selected\n' "$lane" ;; esac
done >>"$OUT_DIR/results.txt"

diagnostics() {
  phase=$1
  cat /proc/stat >"$OUT_DIR/proc-stat.$phase"
  cat /proc/interrupts >"$OUT_DIR/interrupts.$phase"
  set -f
  for diag_iface in $IFACES; do
    iface_name "$diag_iface" || die "Invalid IFACES entry"
    for spec in S:stats k:features; do
      dest="$OUT_DIR/ethtool-$diag_iface-${spec#*:}.$phase"
      if ! ethtool "-${spec%:*}" "$diag_iface" >"$dest" 2>&1; then
        printf 'diagnostic unavailable: %s\n' "${dest##*/}" >>"$OUT_DIR/results.txt"
      fi
    done
  done
  set +f
}
if [ "$mode" = endpoint ]; then diagnostics before; fi
for lane in $lanes; do
  pick_lane "$lane"
  for proto in tcp udp; do
    for direction in forward reverse; do run_iperf "$lane" "$direction" "$proto"; done
  done
done
if [ "$mode" = endpoint ]; then diagnostics after; fi
printf 'status=%s-measured\n' "$mode" >"$OUT_DIR/status.next"
mv "$OUT_DIR/status.next" "$OUT_DIR/status.txt"
printf '%s measurements stored in %s (no performance threshold applied)\n' "$mode" "$OUT_DIR"
