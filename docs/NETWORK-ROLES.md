# Network Roles & UCI Configuration Guide (Gate G7)

> **Status (`Wireless / Role 4 / Internet DHCP+SQM VERIFIED on Bank-0 squashfs; Wired WAN & Bridge Roles DEFERRED`):** All role templates below align with OpenWrt `netifd` / `firewall4` / DSA conventions on `dlink,r15-a1` (`lan1`, `lan2`, `lan3`, `wan`), and both wireless PHYs (`rtw89_8852ae` on 5 GHz and native `rtl8192fe` on 2.4 GHz) are live in persistent Bank-0 `squashfs`. `Role 1a` `wan` DHCP, `Role 4` (`4addr` WDS repeater + dual-band APs), live dual-band upstream DHCP/NAT (`1.1.1.1` + TLS HTTPS + `SQM/CAKE` `0` drops), and `WireGuard` (`wg_g7test`) are verified; wired `Role 1b/1c` (Static/PPPoE/`802.1Q` WAN) and `Role 2/3` (wired AP/Repeater) are **ignored/deferred for now** alongside the remaining LAN/WAN wired benchmarks (`UNVERIFIED - community test wanted` for ISP PPPoE).

## Hardware Interface Baseline

From [02_network](../openwrt-overlay/openwrt-target.patch) and DTS:
- LAN switch ports: `lan1`, `lan2`, `lan3` (bridged in `br-lan`) — *`lan3` `1000Mb/s Full` (`0` CRC/discards) & `lan1` `100Mb/s` (`94.7/94.2 Mbps`) `VERIFIED`; `lan2`, sustained `1 Gbps` `iperf3`, and wired `Role 2/3` ignored/deferred for now*
- WAN switch port: `wan` — *`1000Mb/s Full` (`0` CRC/discards), `Role 1a` DHCP (`20/20` `1472 B` ping + `2.16 MB` HTTP) `VERIFIED`; Static/PPPoE/VLAN (`Role 1b/1c`) deferred*
- 5 GHz radio (`RTL8852AE`): `rtw89_8852ae` (`radio0`/`radio1` depends on probe order) — *`G1`/`G3`/`G4`, `Role 4` (`4addr` WDS), upstream DHCP/NAT, and `SQM/CAKE` `VERIFIED` live on flash; `G1b` distance parity and AX6000 inter-AP FT deferred/open*
- 2.4 GHz radio (`RTL8192FE`): `kmod-rtl8192fe` (`radio0`/`radio1` depends on probe order) — *`G2`/`G5`, `WPA2`/`WPA3-SAE`, `HT40+/-`, `11r`/`k`/`v`, `STA-first`/`AP-first` multi-VIF, RFE3 thermal tracking, and upstream DHCP/NAT + concurrent AP `VERIFIED` live on flash; `40 MHz` STA and downstream `iperf3` optional/open*

## Which Files to Edit

- `/etc/config/network`: Bridge (`br-lan`), `wan` (`dhcp`, `static`, `pppoe`), VLAN filtering (`bridge-vlan`), IPv6 (`wan6`)
- `/etc/config/firewall`: Zone assignments (`lan`, `wan`, NAT/masquerading)
- `/etc/config/dhcp`: `dnsmasq` server (`ignore '1'` on bridged AP / repeater roles) and `odhcpd`
- `/etc/config/wireless`: Radio band/country (`country 'IN'`), AP/STA/WDS `wds '1'`, `ieee80211r`/`k`/`v`

---

## Role 1: Standard Router (DHCP / Static / PPPoE / VLAN-Tagged WAN / IPv6)

**Required packages:** `firewall4`, `nftables`, `ppp-mod-pppoe`, `odhcp6c`, `kmod-nf-nathelper`.

### 1a. DHCP + IPv6 WAN (OpenWrt Default)

`/etc/config/network` excerpt:
```uci
config device
	option name 'br-lan'
	option type 'bridge'
	list ports 'lan1'
	list ports 'lan2'
	list ports 'lan3'

config interface 'lan'
	option device 'br-lan'
	option proto 'static'
	option ipaddr '192.168.1.1'
	option netmask '255.255.255.0'
	option ip6assign '60'

config interface 'wan'
	option device 'wan'
	option proto 'dhcp'

config interface 'wan6'
	option device 'wan'
	option proto 'dhcpv6'
```

### 1b. Static WAN

Replace `'wan'` proto with:
```uci
config interface 'wan'
	option device 'wan'
	option proto 'static'
	option ipaddr '192.0.2.10'
	option netmask '255.255.255.0'
	option gateway '192.0.2.1'
	list dns '192.0.2.1'
```

### 1c. PPPoE + Optional 802.1Q VLAN Tag on `wan` (e.g. VLAN `100`)

> **Safe Test Method:** Never run destructive tests against a live ISP line. Test PPPoE/VLAN against a local Linux host running `pppoe-server` (`rp-pppoe`) or a second OpenWrt router bridged to `wan` with an 802.1Q interface (`eth0.100`).

```uci
config device
	option type '8021q'
	option ifname 'wan'
	option vid '100'
	option name 'wan.100'

config interface 'wan'
	option device 'wan.100'
	option proto 'pppoe'
	option username 'testuser'
	option password 'replace-me'
	option ipv6 'auto'
```

---

## Role 2: Bridged AP (Dumb AP)

All 4 Ethernet ports (`lan1..lan3`, `wan`) plus local Wi-Fi APs bridge into the upstream LAN; routing/DHCP/NAT are handled upstream.

`/etc/config/network`:
```uci
config device
	option name 'br-lan'
	option type 'bridge'
	list ports 'lan1'
	list ports 'lan2'
	list ports 'lan3'
	list ports 'wan'

config interface 'lan'
	option device 'br-lan'
	option proto 'dhcp'
	# Or proto 'static' with gateway/dns pointing at upstream router
```

Disable DHCP/DNS server on LAN in `/etc/config/dhcp`:
```uci
config dhcp 'lan'
	option interface 'lan'
	option ignore '1'
```

Stop/disable `firewall` if acting purely as an L2 AP (`/etc/init.d/firewall disable`).

---

## Role 3: Wired Repeater (`wan` Port Into `br-lan`)

Identical L2 bridge topology to Bridged AP (`wan` added to `br-lan` ports alongside `lan1..lan3`), propagating an upstream router's Ethernet subnet onto local LAN ports and R15 Wi-Fi APs. Verify `dnsmasq` `option ignore '1'` and `odhcpd` disabled (`ra='disabled'`, `dhcpv6='disabled'`) so no rogue DHCP/RA collides on the upstream network.

---

## Role 4: Wireless Repeater (`4addr` WDS STA Bridged Into `br-lan`)

Bridges `lan1`–`lan3` and local APs over one 5 GHz `4addr` (`wds '1'`) STA uplink; `wan` stays outside `br-lan`. Do not cable a LAN port back to the same upstream network. Historical WDS results do not qualify this single-uplink template.

`/etc/config/wireless` excerpt (requires Gate `G3` WDS pass and `country 'IN'` — verify which UCI `radioX` matches the `5 GHz` `0x8852` PCIe path first via `uci show wireless | grep path` instead of assuming `radio0`):
```uci
config wifi-device '<RADIO_5G>'
	option type 'mac80211'
	option band '5g'
	option channel '36'
	option htmode 'HE80'
	option country 'IN'

config wifi-iface 'wwan_wds'
	option device '<RADIO_5G>'
	option network 'lan'
	option mode 'sta'
	option wds '1'
	option ssid 'UPSTREAM_SSID'
	option encryption 'psk2'
	option key 'replace-with-psk'

config wifi-iface 'ap_lan'
	option device '<RADIO_5G>'
	option network 'lan'
	option mode 'ap'
	option ssid 'LOCAL_AP_SSID'
	option encryption 'psk2'
	option key 'replace-with-psk'
```

Disable LAN DHCP/RA in `/etc/config/dhcp` and set `lan` to a DHCP client for this template. Do not add a wired WAN port, bridge VLAN, or a second STA, mesh, or WDS AP to `br-lan`. After applying, run the [WDS role verifier](../openwrt-overlay/g6-draft/automation/profiles/verify-wireless-repeater-wds.sh). Its checks do not replace a forwarded client traffic test.

---

## Contribute or Add Your Own Role Profile (`help wanted`)

1. Validate your UCI config syntax on-device (`uci show network`, `ubus call network.interface.lan status`, `nft list ruleset`).
2. Add a sanitized role section or tested template profile via Pull Request to `docs/NETWORK-ROLES.md` (use placeholder SSIDs/keys and RFC 5737 `192.0.2.0/24` or `192.168.1.x` examples — never real credentials, MACs, or private WAN IPs).
3. Update [STATUS.md](STATUS.md) evidence once tested, or open a **Test Report** issue using `.github/ISSUE_TEMPLATE/test_report.yml`.


### Profile ownership and safe transitions

Profiles own the wired LAN interface, canonical br-lan port list, named WAN/WAN6
interfaces and WAN VLAN, LAN DHCP service, and the named WDS station. The supplied
routed profiles keep existing APs attached solely to LAN. Transparent profiles
replace only their named AP entries. Move or disable other active LAN AP/station
entries before adopting a transparent profile. Custom bridge VLANs, competing
uplinks, routes/rules bound to the owned interfaces, and overlapping DHCP/relay
sections require explicit migration rather than being deleted or silently retained.

Firewall policy is never rewritten by the helper. Routed profiles require one
LAN zone, one masquerading WAN zone containing wan and wan6, and one LAN-to-WAN
forwarding. Site-specific rules and unrelated interface and service settings stay
owned by the operator. The timed transaction does not replace live role, forwarding,
DHCP, or recovery qualification.
