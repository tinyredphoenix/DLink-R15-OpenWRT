#!/bin/sh
# Rewrite UCI device references for detected 5g/2g radios without mutating SSIDs, keys, or other fields.
set -eu

radio() {
  band=$1
  found=
  for dev in $(uci show wireless | sed -n 's/^wireless\.\([A-Za-z0-9_]*\)=wifi-device$/\1/p'); do
    [ "$(uci -q get "wireless.$dev.band")" = "$band" ] || continue
    [ -z "$found" ] || return 1
    found=$dev
  done
  [ -n "$found" ] && printf '%s\n' "$found"
}

r5=$(radio 5g)
r2=$(radio 2g)
[ -n "$r5" ] && [ -n "$r2" ] || { echo "Unable to resolve both 5g and 2g wifi-device entries" >&2; exit 1; }

awk -v r5="$r5" -v r2="$r2" -v quote="'" '
{
  if ($0 ~ /^set wireless[.]radio0([.=])/) {
    sub(/^set wireless[.]radio0/, "set wireless." r5)
  } else if ($0 ~ /^set wireless[.]radio1([.=])/) {
    sub(/^set wireless[.]radio1/, "set wireless." r2)
  } else if ($0 ~ /^set wireless[.][A-Za-z0-9_]+[.]device=/) {
    pos = index($0, "=")
    value = substr($0, pos + 1)
    if (value == quote "radio0" quote)
      $0 = substr($0, 1, pos) quote r5 quote
    else if (value == quote "radio1" quote)
      $0 = substr($0, 1, pos) quote r2 quote
  }
  print
}' "$1"
