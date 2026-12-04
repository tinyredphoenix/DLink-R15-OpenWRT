#!/bin/sh
# Collect bounded, timestamped evidence; never start traffic or change the router.
set -eu
umask 077
export LC_ALL=C
script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$script_dir/r15-qualify-common.sh"
sys=/sys
proc=/proc
board=/tmp/sysinfo/board_name
tmp_mount=/tmp
net_mount=/mnt

: "${OUT_DIR:=/tmp/r15-soak-$(date -u +%Y%m%dT%H%M%SZ)}"
: "${SOAK_MODE:=idle}"
: "${DURATION_SECONDS:=259200}"
: "${INTERVAL_SECONDS:=60}"
: "${MAX_LAG_SECONDS:=15}"
: "${LOG_LINES:=200}"
: "${ETH_IFACE:=eth0}"
: "${LOAD_IFACE:=}"
: "${SOAK_REQUIRE_SER:=0}"

die() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
uint() {
  case "$1" in ''|0*|*[!0-9]*) return 1 ;; esac
  [ "${#1}" -le 6 ] && [ "$1" -ge "$2" ] && [ "$1" -le "$3" ]
}
iface_name() {
  case "$1" in ''|-*|*[!A-Za-z0-9_.-]*) return 1 ;; esac
  [ "${#1}" -le 15 ]
}
case "$SOAK_MODE" in
  idle) [ -z "$LOAD_IFACE" ] && [ "$SOAK_REQUIRE_SER" = 0 ] || die "Idle mode cannot request load or SER polling" ;;
  loaded) iface_name "$LOAD_IFACE" || die "Loaded mode requires LOAD_IFACE and externally driven traffic" ;;
  *) die "Use SOAK_MODE=idle or loaded" ;;
esac
case "$SOAK_REQUIRE_SER" in 0|1) ;; *) die "SOAK_REQUIRE_SER must be 0 or 1" ;; esac
uint "$DURATION_SECONDS" 1 604800 &&
  uint "$INTERVAL_SECONDS" 5 3600 &&
  uint "$MAX_LAG_SECONDS" 1 "$INTERVAL_SECONDS" &&
  uint "$LOG_LINES" 1 1000 && iface_name "$ETH_IFACE" || die "Invalid soak bounds or Ethernet interface"
[ "$(id -u)" -eq 0 ] && [ "$(cat "$board")" = dlink,r15-a1 ] || die "Run as root on dlink,r15-a1"
for tool in awk df du uci iw ethtool logread timeout readlink; do
  command -v "$tool" >/dev/null || die "Missing $tool"
done

# Canonicalize before opening the output. Reject ambiguous paths rather than
# interpreting mountinfo's escapes. Use a relative CWD pinned to the disk
# mount so loss of a network mount cannot redirect writes to flash.
case "$OUT_DIR" in /*) ;; *) die "OUT_DIR must be an absolute path" ;; esac
name=${OUT_DIR##*/}
case "$name" in ''|.*|-*|*[!A-Za-z0-9_.-]*) die "Use a new, simple output directory name" ;; esac
parent=$(CDPATH='' cd -P -- "$(dirname -- "$OUT_DIR")" && pwd -P) || die "Output parent must already exist"
case "$parent" in *[!A-Za-z0-9_./-]*) die "Unsupported output parent path" ;; esac
mount_record() {
  awk -v path="$1" '
    $5=="/" || $5==path || index(path, $5 "/")==1 {
      if (length($5)<best) next
      rows=length($5)==best ? rows+1 : 1
      for (i=7;i<NF;i++) if ($i=="-") break
      best=length($5)
      record=$1 " " $3 " " $5 " " $(i+1)
    }
    END { if (rows!=1) exit 1; print record }
  ' "$proc/self/mountinfo"
}
mount=$(mount_record "$parent") || die "Could not resolve a unique output mount"
# Use only /tmp's real tmpfs, or a network filesystem actually mounted beneath /mnt.
case "$mount" in
  *" $tmp_mount tmpfs") : "${MAX_SAMPLES:=12}"; limit=120 ;;
  *" $net_mount/"*" nfs"|*" $net_mount/"*" nfs4"|*" $net_mount/"*" cifs"|*" $net_mount/"*" smb3")
    : "${MAX_SAMPLES:=120}"; limit=10000 ;;
  *) die "Refusing output outside /tmp tmpfs or an NFS/SMB mount under /mnt" ;;
esac
uint "$MAX_SAMPLES" 1 "$limit" || die "Invalid MAX_SAMPLES; retention cannot be disabled"
cd -P -- "$parent" || die "Could not pin the output mount"
[ "$(mount_record "$parent")" = "$mount" ] || die "Output mount changed before creating the run"
mkdir -m 700 -- "$name" && cd -P -- "$name" || die "Output run directory already exists or is inaccessible"

fail_reason=collector
terminal=0
on_exit() {
  rc=$1
  trap - 0
  trap '' HUP INT TERM
  if [ "$terminal" -eq 0 ]; then
    printf 'failed %s\n' "$fail_reason" >>manifest.txt || :
    [ "$rc" -ne 0 ] || rc=1
  fi
  exit "$rc"
}
trap 'on_exit "$?"' 0
trap 'fail_reason=interrupted; exit 129' HUP
trap 'fail_reason=interrupted; exit 130' INT
trap 'fail_reason=interrupted; exit 143' TERM

uptime_s() (
  read -r elapsed _ <"$proc/uptime" || exit 1
  elapsed=${elapsed%%.*}
  case "$elapsed" in ''|*[!0-9]*) exit 1 ;; esac
  [ "${#elapsed}" -le 9 ] && printf '%s\n' "$elapsed"
)
boot_now() { cat "$proc/sys/kernel/random/boot_id"; }
bounded() { timeout -k 2 8 "$@"; }
snapshot() (
  output=$1
  shift
  # Bound individual outputs, including diagnostics with many Wi-Fi stations.
  ulimit -f 512
  if ! bounded "$@" >"$output" 2>"$output.stderr"; then exit 1; fi
  [ -s "$output" ]
)
load_bytes() (
  for direction in rx tx; do
    read -r count <"$sys/class/net/$LOAD_IFACE/statistics/${direction}_bytes" || exit 1
    case "$count" in ''|*[!0-9]*) exit 1 ;; esac
    printf '%s\n' "$count"
  done
)
load_increases() {
  printf '%s\n%s\n' "$1" "$2" | awk '
    NR<=2 { old[NR]=$0 }
    NR>2 {
      b=old[NR-2]; a=$0
      if (!(length(a)>length(b) || (length(a)==length(b) && ("v" a)>("v" b)))) bad=1
    }
    END { exit (bad || NR!=4) }
  '
}

printf 'r15-soak-v1\n' >manifest.txt
fail_reason=preflight
r2=$(qual_radio 2g) && r5=$(qual_radio 5g) || die "Missing unique radio definitions"
pci2=$(qual_pci "$sys" "$r2" 0x818c rtl8192fe) &&
  pci5=$(qual_pci "$sys" "$r5" 0x8852 rtw89_8852ae) || die "Missing verified PCI bindings"
phy2=$(qual_phy "$pci2") && phy5=$(qual_phy "$pci5") || die "Missing verified PHYs"
boot=$(boot_now) && [ -n "$boot" ] || die "Missing boot identity"
qual_aer_snapshot aer-baseline.txt "$pci2" "$pci5" || die "Incomplete PCI AER baseline"
if [ "$SOAK_MODE" = loaded ]; then before_load=$(load_bytes) || die "Missing load interface counters"; fi
start=$(uptime_s) || die "Missing monotonic clock"
n=$(((DURATION_SECONDS + INTERVAL_SECONDS - 1) / INTERVAL_SECONDS))
printf 'start %s %s %s %s %s %s\n' "$boot" "$start" "$DURATION_SECONDS" "$INTERVAL_SECONDS" "$MAX_LAG_SECONDS" "$SOAK_MODE" >>manifest.txt

i=1
while [ "$i" -le "$n" ]; do
  due=$((i * INTERVAL_SECONDS))
  [ "$due" -le "$DURATION_SECONDS" ] || due=$DURATION_SECONDS
  fail_reason=schedule
  now=$(uptime_s) || die "Missing monotonic clock"
  if [ "$now" -lt "$((start + due))" ]; then sleep "$((start + due - now))"; fi
  now=$(uptime_s) || die "Missing monotonic clock"
  elapsed=$((now - start))
  [ "$elapsed" -ge "$due" ] && [ "$elapsed" -le "$((due + MAX_LAG_SECONDS))" ] ||
    die "Missed sample $i (due ${due}s, current ${elapsed}s)"

  fail_reason=boot_or_mount
  [ "$(boot_now)" = "$boot" ] && [ "$(mount_record "$PWD")" = "$mount" ] ||
    die "Boot identity or output mount changed"
  free=$(bounded df -Pk .) || die "Could not run df"
  avail=$(printf '%s\n' "$free" | awk 'END { if (NF<6 || $(NF-1) !~ /^[0-9]+%$/ || $(NF-2) !~ /^[0-9]+$/) exit 1; print $(NF-2) }') || die "Could not read free space"
  [ "$avail" -ge 16384 ] || die "Less than 16 MiB free space"

  fail_reason=collector
  [ "$(qual_pci "$sys" "$r2" 0x818c rtl8192fe)" = "$pci2" ] &&
    [ "$(qual_pci "$sys" "$r5" 0x8852 rtw89_8852ae)" = "$pci5" ] &&
    [ "$(qual_phy "$pci2")" = "$phy2" ] && [ "$(qual_phy "$pci5")" = "$phy5" ] ||
    die "Radio binding changed during soak"
  sample=$(printf 'sample-%06d' "$i")
  mkdir ".$sample" || die "Could not stage sample $i"
  tmp=".$sample"
  snapshot "$tmp/logread.txt" logread -l "$LOG_LINES" &&
    snapshot "$tmp/meminfo.txt" cat "$proc/meminfo" &&
    snapshot "$tmp/vmstat.txt" cat "$proc/vmstat" &&
    snapshot "$tmp/interrupts.txt" cat "$proc/interrupts" &&
    snapshot "$tmp/proc-stat.txt" cat "$proc/stat" &&
    snapshot "$tmp/ethernet.txt" ethtool -S "$ETH_IFACE" &&
    snapshot "$tmp/iw-dev.txt" iw dev || die "Required collector failed for sample $i"

  wdevs=$(awk '$1=="Interface" { print $2 }' "$tmp/iw-dev.txt")
  [ -n "$wdevs" ] || die "No live Wi-Fi interfaces in sample $i"
  set -f
  for wdev in $wdevs; do
    iface_name "$wdev" || die "Unexpected wireless interface name"
    [ ! -e "$tmp/station-$wdev.txt" ] || die "Duplicate wireless interface"
    # No associated stations is valid; command failure is not.
    ( ulimit -f 512; bounded iw dev "$wdev" station dump ) >"$tmp/station-$wdev.txt" 2>&1 ||
      die "Station collector failed for $wdev"
  done
  set +f
  snapshot "$tmp/rtl8192fe-stats.txt" cat "$sys/kernel/debug/ieee80211/$phy2/rtl8192fe/stats" &&
    snapshot "$tmp/rtl8192fe-status.txt" grep -E '^cal_loaded: 1([[:space:]]|$)' "$sys/kernel/debug/ieee80211/$phy2/rtl8192fe/cal" &&
    qual_aer_snapshot "$tmp/pci-aer.txt" "$pci2" "$pci5" || die "Required radio counters or calibration status absent"
  fail_reason=aer
  qual_aer_equal aer-baseline.txt "$tmp/pci-aer.txt" >"$tmp/aer-delta.txt" ||
    die "PCI AER counters changed during sample $i"

  if [ "$SOAK_MODE" = loaded ]; then
    fail_reason=ser
    ser_file="$sys/kernel/debug/ieee80211/$phy5/rtw89/ser_counters"
    if [ -r "$ser_file" ]; then
      snapshot "$tmp/rtw89-ser.txt" cat "$ser_file" || die "5 GHz SER collector failed"
    else
      printf 'SER unavailable\n' >"$tmp/rtw89-ser-status.txt"
      [ "$SOAK_REQUIRE_SER" -eq 0 ] || die "5 GHz SER counters are required but unavailable"
    fi
    fail_reason=load
    after_load=$(load_bytes) && load_increases "$before_load" "$after_load" ||
      die "Load interface RX and TX did not both grow in sample $i"
    printf '%s\n' "$after_load" >"$tmp/load-rx-tx.txt"
    before_load=$after_load
  fi
  fail_reason=sample_publish
  usage=$(bounded du -sk "$tmp") || die "Could not run du"
  disk=$(printf '%s\n' "$usage" | awk 'NR==1 && $1~/^[0-9]+$/ { print $1 }') ||
    die "Could not measure sample size"
  [ -n "$disk" ] && [ "$disk" -le 1024 ] || die "Sample exceeded 1 MiB storage budget"
  [ "$(boot_now)" = "$boot" ] && [ "$(mount_record "$PWD")" = "$mount" ] ||
    die "Boot identity or output mount changed in a sample"
  finished=$(uptime_s) || die "Missing monotonic clock"
  complete=$((finished - start))
  [ "$complete" -ge "$elapsed" ] && [ "$complete" -le "$((due + MAX_LAG_SECONDS))" ] ||
    die "Collection missed the deadline for sample $i"
  mv -- "$tmp" "$sample"
  printf 'sample %s %s %s %s %s\n' "$i" "$due" "$elapsed" "$complete" "$boot" >>manifest.txt

  fail_reason=retention
  if [ "$i" -gt "$MAX_SAMPLES" ]; then
    old=$(printf 'sample-%06d' "$((i - MAX_SAMPLES))")
    [ -d "$old" ] && [ ! -L "$old" ] && rm -r -- "$old" || die "Could not enforce sample retention"
  fi
  i=$((i + 1))
done
fail_reason=finalize
[ "$(boot_now)" = "$boot" ] && [ "$(mount_record "$PWD")" = "$mount" ] || die "Lost boot or mount continuity"
printf 'complete %s %s %s\n' "$n" "$complete" "$boot" >>manifest.txt
terminal=1
printf 'Collected %s scheduled samples under %s/%s; review counters and peer logs separately.\n' "$n" "$parent" "$name"
