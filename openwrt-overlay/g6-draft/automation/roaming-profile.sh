# SPDX-License-Identifier: GPL-2.0-only
# All FT validation runs on the private staging config, not on live UCI.
ft_error() { printf 'FT profile refused: %s\n' "$*" >&2; return 1; }
ft_get() { staged_uci -q get "$1"; }

ft_mac() {
	[ "$1" != 00:00:00:00:00:00 ] &&
		printf '%s\n' "$1" | LC_ALL=C grep -Eq '^[0-9a-f][02468ace](:[0-9a-f]{2}){5}$'
}

ft_nasid() {
	[ -n "$1" ] && [ "${#1}" -le 48 ] &&
		case "$1" in *[!a-zA-Z0-9_.-]*) false ;; *) true ;; esac
}

ft_entries() (
	local kind="$1" data="$2" own="$3" item mac id key count=0 seen=' '
	set -f
	# UCI get quotes a list member containing spaces. Split its quoted
	# records without eval, then allow only the three atom fields below.
	while [ -n "$data" ]; do
		case "$data" in \'*) ;; *) return 1 ;; esac
		data=${data#\'}
		item=${data%%\'*}
		[ "$item" != "$data" ] || return 1
		data=${data#*\'}
		case "$data" in ''|' '*) data=${data# } ;; *) return 1 ;; esac
		set -- $item
		[ "$#" -eq 3 ] || return 1
		mac=$1 id=$2 key=$3
		count=$((count + 1))
		ft_mac "$mac" && [ "$mac" != "$own" ] || return 1
		case "$seen" in *" $mac "*) return 1 ;; esac
		seen="$seen$mac "
		case "$kind" in
		r0kh) ft_nasid "$id" || return 1 ;;
		r1kh) ft_mac "$id" || return 1 ;;
		*) return 1 ;;
		esac
		case "$key" in ''|*[!0-9a-f]*) return 1 ;; esac
		[ "${#key}" -eq 64 ] || return 1
		case "$key" in *[!0]*) ;; *) return 1 ;; esac
		printf '%s %s %s\n' "$mac" "$id" "$key"
	done
	[ "$count" -ge 2 ]
)

ft_peer_key() {
	# The tuple list is read from standard input, never from an argv.
	awk -v peer="$1" -v id="$2" '$1 == peer && $2 == id { print $3 }'
}

ft_bss() (
	LC_ALL=C
	export LC_ALL
	local bss="wireless.$1" band="$2" radio key ssid domain nas mac r0 r1 v
	radio=$(ft_get "$bss.device") && key=$(ft_get "$bss.key") &&
		ssid=$(ft_get "$bss.ssid") && domain=$(ft_get "$bss.mobility_domain") &&
		nas=$(ft_get "$bss.nasid") && mac=$(ft_get "$bss.macaddr") || return 1
	case "$radio" in ''|*[!a-zA-Z0-9_]*) return 1 ;; esac
	case "$domain" in *[!a-fA-F0-9]*) return 1 ;; esac
	case "$ssid$key" in *[[:cntrl:]]*) return 1 ;; esac
	[ "${#domain}" -eq 4 ] && [ -n "$ssid" ] && [ "${#ssid}" -le 32 ] &&
		[ "${#key}" -ge 8 ] && [ "${#key}" -le 63 ] &&
		ft_nasid "$nas" && ft_mac "$mac" || return 1
	[ "$(ft_get "wireless.$radio")" = wifi-device ] &&
		[ "$(ft_get "wireless.$radio.band")" = "$band" ] &&
		[ "$(ft_get "wireless.$radio.disabled" || printf 0)" = 0 ] &&
		[ "$(ft_get "$bss")" = wifi-iface ] &&
		[ "$(ft_get "$bss.disabled" || printf 0)" = 0 ] &&
		[ "$(ft_get "$bss.network")" = lan ] && [ "$(ft_get "$bss.mode")" = ap ] &&
		[ "$(ft_get "$bss.encryption")" = sae ] &&
		[ "$(ft_get "$bss.ieee80211w")" = 2 ] || return 1
	for v in ieee80211r rrm_neighbor_report rrm_beacon_report bss_transition; do
		[ "$(ft_get "$bss.$v")" = 1 ] || return 1
	done
	case "$(ft_get "$bss.ft_over_ds")" in 0|1) ;; *) return 1 ;; esac
	r0=$(ft_get "$bss.r0kh") && r1=$(ft_get "$bss.r1kh") || return 1
	ft_entries r0kh "$r0" "$mac" >"$txn/$1.r0" &&
		ft_entries r1kh "$r1" "$mac" >"$txn/$1.r1" || return 1
	[ "$(awk '{print $1}' "$txn/$1.r0" | LC_ALL=C sort)" = 	  "$(awk '{print $1}' "$txn/$1.r1" | LC_ALL=C sort)" ]
)

ft_validate() (
	local field a b mac5 mac24 nas5 nas24 k0 k1 k2 k3 section idx
	export LC_ALL=C
	ft_bss roam5 5g && ft_bss roam24 2g ||
		{ ft_error 'expected enabled 5 GHz and 2.4 GHz FT-SAE APs with valid peer tables'; return 1; }
	for field in ssid key mobility_domain ft_over_ds; do
		[ "$(ft_get "wireless.roam5.$field")" = "$(ft_get "wireless.roam24.$field")" ] ||
			{ ft_error "the two BSSes disagree on $field"; return 1; }
	done
	mac5=$(ft_get wireless.roam5.macaddr)
	mac24=$(ft_get wireless.roam24.macaddr)
	nas5=$(ft_get wireless.roam5.nasid)
	nas24=$(ft_get wireless.roam24.nasid)
	[ "$mac5" != "$mac24" ] && [ "$nas5" != "$nas24" ] ||
		{ ft_error 'local BSSIDs and NAS IDs must be distinct'; return 1; }
	k0=$(ft_peer_key "$mac24" "$nas24" <"$txn/roam5.r0")
	k1=$(ft_peer_key "$mac5" "$mac5" <"$txn/roam24.r1")
	k2=$(ft_peer_key "$mac5" "$nas5" <"$txn/roam24.r0")
	k3=$(ft_peer_key "$mac24" "$mac24" <"$txn/roam5.r1")
	[ -n "$k0" ] && [ -n "$k2" ] && [ "$k0" = "$k1" ] && [ "$k2" = "$k3" ] ||
		{ ft_error 'local AP key holders do not form reciprocal FT pairs'; return 1; }
	[ "$(ft_get usteer.main)" = usteer ] &&
		[ "$(ft_get usteer.main.enabled)" = 1 ] &&
		[ "$(ft_get usteer.main.network)" = lan ] ||
		{ ft_error 'usteer must be enabled for LAN'; return 1; }
	idx=$(staged_uci -X show wireless) || return 1
	for section in $(printf '%s\n' "$idx" | sed -n 's/^wireless\.\([a-zA-Z0-9_]*\)=wifi-iface$/\1/p'); do
		case "$section" in roam5|roam24) continue ;; esac
		[ "$(ft_get "wireless.$section.mode" || :)" = ap ] || continue
		[ "$(ft_get "wireless.$section.disabled" || printf 0)" = 0 ] || continue
		a=$(ft_get "wireless.$section.device" || :)
		[ -z "$a" ] || [ "$(ft_get "wireless.$a.disabled" || printf 0)" = 0 ] || continue
		b=$(ft_get "wireless.$section.network" || :)
		case " $b " in
		*" lan "*) ft_error "disable or migrate the existing LAN AP $section explicitly"; return 1 ;;
		esac
		a=$(ft_get "wireless.$section.macaddr" || :)
		case "$a" in "$mac5"|"$mac24") ft_error "BSSID is already assigned to $section"; return 1 ;; esac
	done
	# These temporary projections contain keys; do not leave them in logs.
	rm -f "$txn/roam5.r0" "$txn/roam5.r1" "$txn/roam24.r0" "$txn/roam24.r1"
)

prepare_ft() (
	local cfg section
	trap 'rm -f "$txn"/roam5.r[01] "$txn"/roam24.r[01]' EXIT
	mkdir "$txn/original" "$txn/staged" "$txn/override" "$txn/delta" || return 1
	for cfg in $config_inputs; do
		[ -f "$config_dir/$cfg" ] && [ ! -L "$config_dir/$cfg" ] || return 1
		cp -p "$config_dir/$cfg" "$txn/original/$cfg" || return 1
		cp -p "$config_dir/$cfg" "$txn/staged/$cfg" || return 1
	done
	for section in wireless.roam5 wireless.roam24 usteer.main; do
		if staged_uci -q get "$section" >/dev/null; then staged_uci delete "$section" || return 1; fi
	done
	# This mode accepts only the named BSS options and a single usteer section.
	# r0kh/r1kh are actual list entries; scalar assignments are not equivalent.
	awk '/^[[:space:]]*(#|$)/ {next}
	     /^add_list wireless\.roam(5|24)\.(r0kh|r1kh)=/ {next}
	     /^set wireless\.roam(5|24)(=|\.(device|network|mode|ssid|encryption|ieee80211w|key|ieee80211r|mobility_domain|nasid|macaddr|ft_over_ds|ieee80211k|rrm_neighbor_report|rrm_beacon_report|ieee80211v|bss_transition)=)/ {next}
	     /^set usteer\.main(=|\.(enabled|network|syslog|debug_level|local_mode|signal_diff_threshold)=)/ {next}
	     {exit 1}' "$profile_file" ||
		{ ft_error 'unexpected option in the roaming profile'; return 1; }
	sh "$script_dir/render-radio-profile.sh" "$profile_file" >"$txn/commands" || return 1
	if ! staged_uci batch <"$txn/commands" >"$txn/batch.out" 2>"$txn/batch.err" ||
	   [ -s "$txn/batch.err" ]; then
		ft_error 'UCI staging failed; inspect private diagnostics'
		return 1
	fi
	for cfg in $configs; do
		staged_uci commit "$cfg" || return 1
		staged_uci export "$cfg" >/dev/null || return 1
	done
	[ "$(ft_get network.lan)" = interface ] && [ "$(ft_get network.lan.device)" = br-lan ] &&
		ft_validate && no_pending_uci && originals_unchanged
)
