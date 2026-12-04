#!/bin/sh
# Shared, read-only checks for r15-datapath-qualify.sh and host fixtures.

qual_radio() (
  config=$(uci -X show wireless) || exit 1
  names=$(printf '%s\n' "$config" |
    sed -n 's/^wireless\.\([A-Za-z0-9_][A-Za-z0-9_]*\)=wifi-device$/\1/p') || exit 1
  found=
  for radio in $names; do
    [ "$(uci -q get "wireless.$radio.band")" = "$1" ] || continue
    [ -z "$found" ] || exit 1
    [ "$(uci -q get "wireless.$radio.type")" = mac80211 ] || exit 1
    found=$radio
  done
  [ -n "$found" ] && printf '%s\n' "$found"
)

qual_pci() (
  sys=$1 radio=$2 device=$3 driver=$4
  path=$(uci -q get "wireless.$radio.path") || exit 1
  # Only admit a literal, unambiguous device-path suffix on this two-radio board.
  case "/$path/" in *//*|*/./*|*/../*|*[!A-Za-z0-9_.:/-]*) exit 1 ;; esac
  [ -z "$(uci -q get "wireless.$radio.phy")" ] &&
    [ -z "$(uci -q get "wireless.$radio.macaddr")" ] &&
    [ -z "$(uci -q get "wireless.$radio.radio")" ] || exit 1
  found=
  for entry in "$sys/bus/pci/devices/"*; do
    [ -d "$entry" ] || continue
    bind=$(readlink -f "$entry/driver") || continue
    [ "$bind" = "$sys/bus/pci/drivers/$driver" ] || continue
    # A module reload would affect every device bound to this driver.
    [ -z "$found" ] || exit 1
    endpoint=$(readlink -f "$entry") || exit 1
    case "$endpoint" in "$sys/devices/$path"|"$sys/devices/"*"/$path") ;; *) exit 1 ;; esac
    [ "$(cat "$endpoint/vendor")" = 0x10ec ] &&
      [ "$(cat "$endpoint/device")" = "$device" ] || exit 1
    found=$endpoint
  done
  [ -n "$found" ] && printf '%s\n' "$found"
)

qual_phy() (
  found=
  for entry in "$1/ieee80211/"*; do
    [ -d "$entry" ] || continue
    [ "$(readlink -f "$entry/device")" = "$1" ] || exit 1
    phy=${entry##*/}
    case "$phy" in phy*) ;; *) exit 1 ;; esac
    case "${phy#phy}" in ''|*[!0-9]*) exit 1 ;; esac
    [ -z "$found" ] || exit 1
    found=$phy
  done
  [ -n "$found" ] && printf '%s\n' "$found"
)

qual_channels() (
  set -f
  seen=" "
  for ch in $1; do
    case "$ch" in [1-9]|1[0-3]) ;; *) exit 1 ;; esac
    case "$seen" in *" $ch "*) exit 1 ;; esac
    seen="$seen$ch "
    printf '%s\n' "$ch"
  done
  [ "$seen" != " " ]
)

qual_aer_snapshot() (
  out=$1
  shift
  : >"$out" || exit 1
  for endpoint do
    for spec in fatal:FATAL nonfatal:NONFATAL correctable:COR; do
      file="$endpoint/aer_dev_${spec%:*}"
      awk -v key="$file" -v total="TOTAL_ERR_${spec#*:}" '
        NF < 2 || $NF !~ /^[0-9]+$/ || end { bad=1; next }
        {
          count=$NF
          $NF=""
          sub(/[[:space:]]+$/, "")
          gsub(/[[:space:]]+/, " ")
          if (seen[$0]++) bad=1
          printf "%s:%s\t%s\n", key, $0, count
          if ($0 == total) end=1
        }
        END { exit (bad || !end) }
      ' "$file" >>"$out" || exit 1
    done
  done
  [ -s "$out" ]
)

qual_aer_equal() {
  [ -s "$1" ] && [ -s "$2" ] || return 1
  # Compare as decimal strings so increments above awk's exact integer range aren't rounded away.
  awk -F '\t' '
    NF != 2 || $2 !~ /^[0-9]+$/ { bad=1; next }
    NR==FNR { if ($1 in base) bad=1; base[$1]="v" $2; next }
    {
      if (seen[$1]++ || !($1 in base) || base[$1] != "v" $2) {
        printf "AER_CHANGED_OR_INVALID %s\n", $1
        bad=1
      }
    }
    END {
      for (k in base) if (!(k in seen)) { printf "AER_MISSING %s\n", k; bad=1 }
      exit (bad ? 1 : 0)
    }
  ' "$1" "$2"
}

qual_dmesg_delta() {
  [ -s "$1" ] && [ -s "$2" ] || return 1
  # A wrapped/cleared ring cannot prove an error-free run.
  awk '
    NR==FNR { before[FNR]=$0; n=FNR; next }
    { after=FNR }
    FNR<=n && "s" $0 != "s" before[FNR] { bad=1 }
    FNR>n { print }
    END { exit (bad || after<n) }
  ' "$1" "$2"
}

qual_phy_channels() {
  awk -v phy="phy#${1#phy}" -v ifnames="$2" '
    BEGIN {
      n=split(ifnames, names, /[[:space:]]+/)
      if (!n) bad=1
      for (i=1; i<=n; i++) {
        if (names[i] !~ /^[A-Za-z0-9_.-]+$/ || names[i] in expected) bad=1
        expected[names[i]]=1
      }
    }
    $1 ~ /^phy#/ { active=($1==phy); iface=""; next }
    active && ($1=="Interface" || $1=="Unnamed/non-netdev") { iface=$2; next }
    active && $1=="channel" && iface in expected {
      if (seen[iface]++) bad=1
      sub(/^[[:space:]]+/, ""); print
    }
    END {
      for (name in expected) if (!(name in seen)) bad=1
      exit bad
    }
  '
}

qual_channel_matches() {
  awk -v expected="channel $2 (${3} MHz), width: ${4} MHz, center1: ${5} MHz" '
    { seen++; if ($0 != expected && index($0, expected ",") != 1) bad=1 }
    END { exit (!seen || bad) }
  ' "$1"
}
