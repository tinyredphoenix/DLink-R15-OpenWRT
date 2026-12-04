# SPDX-License-Identifier: GPL-2.0-only
# Source inside a role transaction. Read/write only the private UCI staging tree.

role_error() {
	printf '%s\n' "Role profile refused: $*" >&2
	return 1
}

role_get() {
	staged_uci -q get "$1" || :
}

role_sections() {
	local pkg="$1" index
	index=$(staged_uci -X show "$pkg") || return 1
	# Verify each selected section's type with uci before using its values.
	printf '%s\n' "$index" | awk -F= -v pkg="$pkg" '
		$1 ~ ("^" pkg "\\.[a-zA-Z0-9_]+$") && $2 ~ /^[a-zA-Z0-9_-]+$/ {
			sub(/^[^.]+\./, "", $1); print $1
		}'
}

role_list_has() {
	# Match complete list values, with no pathname expansion.
	case " $1 " in
	*" $2 "*) return 0 ;;
	*) return 1 ;;
	esac
}

role_wired_overlap() (
	set -f
	for value in $1; do
		case "$value" in
		wan|wan.*|pppoe-wan|lan[123]|lan[123].*|br-lan|br-lan.*|@wan|@wan6|@lan) return 0 ;;
		esac
	done
	return 1
)

role_logical_overlap() {
	role_list_has "$1" lan || role_list_has "$1" wan || role_list_has "$1" wan6
}

role_preflight() {
	local bridge="$1" section type dev fields sections
	[ "$(role_get "network.$bridge.vlan_filtering")" != 1 ] ||
		{ role_error 'br-lan VLAN filtering is operator-owned; migrate it explicitly'; return 1; }
	sections=$(role_sections network) || return 1
	for section in $sections; do
		case "$section" in "$bridge"|lan|wan|wan6|wan_vlan) continue ;; esac
		type=$(role_get "network.$section")
		dev=$(role_get "network.$section.device")
		case "$type" in
		device|bridge-vlan|interface)
			if [ "$type:$dev" = "bridge-vlan:$bridge" ]; then
				role_error "network.$section adds a VLAN to the profile bridge"
				return 1
			fi
			fields="$dev $(role_get "network.$section.ifname")"
			if [ "$type" = device ]; then
				fields="$fields $(role_get "network.$section.name") $(role_get "network.$section.ports")"
			fi
			if role_wired_overlap "$fields"; then
				role_error "network.$section overlaps the profile's LAN/WAN devices"
				return 1
			fi
			if [ "$type" = interface ]; then
				case "$section" in
				wwan|wwan6)
					[ "$(role_get "network.$section.disabled")" = 1 ] ||
						{ role_error "network.$section is a separate upstream interface"; return 1; }
					;;
				esac
				case "$(role_get "network.$section.proto")" in
				relay)
					if role_logical_overlap "$(role_get "network.$section.network")"; then
						role_error "network.$section relays a profile-owned interface"
						return 1
					fi
					;;
				esac
			fi
			;;
		route|route6|rule|rule6)
			fields="$(role_get "network.$section.interface") $(role_get "network.$section.in") $(role_get "network.$section.out")"
			if role_logical_overlap "$fields"; then
				role_error "network.$section binds a static route/rule to the changing topology"
				return 1
			fi
			;;
		esac
	done

	# Stale LAN DHCP/relay sections must not survive beside the owned service.
	sections=$(role_sections dhcp) || return 1
	for section in $sections; do
		[ "$section" != lan ] || continue
		type=$(role_get "dhcp.$section")
		case "$type" in
		dhcp|relay)
			fields="$(role_get "dhcp.$section.interface") $(role_get "dhcp.$section.network")"
			if role_logical_overlap "$fields"; then
				role_error "dhcp.$section overlaps the profile's LAN/WAN service"
				return 1
			fi
			;;
		esac
	done
	sections=$(role_sections wireless) || return 1
	for section in $sections; do
		[ "$(role_get "wireless.$section")" = wifi-iface ] || continue
		[ "$(role_get "wireless.$section.disabled")" != 1 ] || continue
		case "$section" in wwan_wds) continue ;; esac
		dev=$(role_get "wireless.$section.device")
		[ -z "$dev" ] || [ "$(role_get "wireless.$dev.disabled")" != 1 ] || continue
		fields=$(role_get "wireless.$section.network")
		type=$(role_get "wireless.$section.mode")
		if [ "$type" = ap ] && [ "$fields" = lan ]; then
			case "$profile:$section" in
			router-*:*|*:ap_lan|*:ap5|*:ap24) continue ;;
			esac
		fi
		if role_logical_overlap "$fields" ||
		   role_list_has "$fields" wwan || role_list_has "$fields" wwan6; then
			role_error "wireless.$section conflicts with the target role; migrate or disable it explicitly"
			return 1
		fi
	done
}

role_firewall_check() {
	local section kind zones sections name src dest lan=0 wan=0 forwarding=0
	sections=$(role_sections firewall) || return 1
	for section in $sections; do
		kind=$(role_get "firewall.$section")
		[ "$(role_get "firewall.$section.enabled")" != 0 ] || continue
		case "$kind" in
		zone)
			name=$(role_get "firewall.$section.name")
			zones=$(role_get "firewall.$section.network")
			if role_wired_overlap "$(role_get "firewall.$section.device")"; then
				role_error "firewall.$section uses raw profile devices instead of logical interfaces"
				return 1
			fi
			case "$name" in
			lan)
				role_list_has "$zones" lan &&
					! role_list_has "$zones" wan &&
					! role_list_has "$zones" wan6 ||
					{ role_error 'firewall lan zone does not own LAN exclusively of WAN'; return 1; }
				lan=$((lan + 1))
				;;
			wan)
				role_list_has "$zones" wan &&
					role_list_has "$zones" wan6 &&
					! role_list_has "$zones" lan &&
					[ "$(role_get "firewall.$section.masq")" = 1 ] ||
					{ role_error 'firewall wan zone needs wan/wan6 and IPv4 masquerading, not LAN'; return 1; }
				wan=$((wan + 1))
				;;
			*)
				if role_logical_overlap "$zones"; then
					role_error "firewall.$section also claims a profile interface"
					return 1
				fi
				;;
			esac
			;;
		forwarding)
			src=$(role_get "firewall.$section.src")
			dest=$(role_get "firewall.$section.dest")
			if [ "$src:$dest" = lan:wan ]; then forwarding=$((forwarding + 1)); fi
			;;
		esac
	done
	[ "$lan:$wan:$forwarding" = 1:1:1 ] ||
		{ role_error 'expected one enabled LAN zone, WAN zone and LAN-to-WAN forwarding'; return 1; }
}

role_validate() {
	local bridge="$1" expected_ports='lan1 lan2 lan3' proto ndp
	[ "$(role_get network.lan)" = interface ] &&
		[ "$(role_get network.lan.device)" = br-lan ] &&
		[ "$(role_get dhcp.lan)" = dhcp ] &&
		[ "$(role_get dhcp.lan.interface)" = lan ] ||
		{ role_error 'staged LAN and DHCP roles are incomplete'; return 1; }
	case "$profile" in
	router-dhcp-ipv6) proto=dhcp ;;
	router-static-ipv6) proto=static ;;
	router-pppoe-ipv6|router-vlan-pppoe-ipv6) proto=pppoe ;;
	bridged-ap|wired-repeater) expected_ports='lan1 lan2 lan3 wan'; proto=none ;;
	wireless-repeater-wds) proto=none ;;
	*) return 1 ;;
	esac
	[ "$(role_get "network.$bridge.ports")" = "$expected_ports" ] ||
		{ role_error 'staged br-lan port list is not the declared profile'; return 1; }
	ndp=$(role_get dhcp.lan.ndp)
	if [ "$proto" = none ]; then
		[ -z "$(role_get network.wan)" ] && [ -z "$(role_get network.wan6)" ] &&
			[ "$(role_get network.lan.proto)" = dhcp ] &&
			[ "$(role_get dhcp.lan.ignore)" = 1 ] &&
			[ "$(role_get dhcp.lan.ra)" = disabled ] &&
			[ "$(role_get dhcp.lan.dhcpv6)" = disabled ] && [ "$ndp" = disabled ] ||
			{ role_error 'transparent role still has WAN or LAN DHCP/RA service'; return 1; }
		return 0
	fi
	[ "$(role_get network.lan.proto)" = static ] &&
		[ "$(role_get network.wan.proto)" = "$proto" ] &&
		[ "$(role_get network.wan6.proto)" = dhcpv6 ] &&
		[ "$(role_get dhcp.lan.ignore)" = 0 ] &&
		[ "$(role_get dhcp.lan.ra)" = server ] &&
		[ "$(role_get dhcp.lan.dhcpv6)" = server ] && [ "$ndp" = disabled ] ||
		{ role_error 'staged router WAN or LAN DHCP/RA service does not match profile'; return 1; }
	role_firewall_check
}
