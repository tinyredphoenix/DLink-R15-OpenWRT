#!/bin/sh
# Prepare one UCI role privately, then apply under an independent rollback timer.
set -eu
umask 077

state_dir=/var/run/r15-role
config_dir=/etc/config
configs='network wireless dhcp'
config_inputs="$configs firewall"
usage() {
  echo "Usage: $0 PROFILE [--dry-run|--apply] [--show-secrets] [--rollback-timeout SEC]" >&2
  echo "       $0 usteer-roaming --profile-file PRIVATE_UCI [--apply] [--rollback-timeout SEC]" >&2
  echo "       $0 --status|--confirm|--rollback TRANSACTION" >&2
  exit 2
}
die() { printf '%s\n' "$*" >&2; exit 1; }
script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
self="$script_dir/apply-role-profile.sh"

select_config_set() {
  case "$1" in
    usteer-roaming)
      configs='wireless usteer'
      # The LAN and nftables policies stay read-only, but detect changes
      # underfoot before enabling a coordinated local mobility domain.
      config_inputs="$configs network firewall"
      ;;
    legacy-role|router-dhcp-ipv6|router-static-ipv6|router-pppoe-ipv6|router-vlan-pppoe-ipv6|bridged-ap|wired-repeater|wireless-repeater-wds)
      configs='network wireless dhcp'
      config_inputs="$configs firewall"
      ;;
    *) return 1 ;;
  esac
}

now() (
  read -r uptime _ </proc/uptime || exit 1
  printf '%s\n' "${uptime%%.*}"
)
validate_timeout() {
  case "$1" in ''|0*|*[!0-9]*) return 1 ;; esac
  [ "${#1}" -le 3 ] && [ "$1" -ge 60 ] && [ "$1" -le 900 ]
}
root_state() {
  [ "$(id -u)" -eq 0 ] || die "Role transactions require root on OpenWrt"
  [ ! -L "$state_dir" ] || die "Unsafe transaction path"
  [ -d "$state_dir" ] || mkdir -m 700 "$state_dir" || [ -d "$state_dir" ] ||
    die "Cannot create the role state directory"
  command -v flock >/dev/null 2>&1 || die "Missing flock"
}
open_lock() {
  # Keep the lock inode stable; a process exit releases its descriptor.
  exec 9>>"$state_dir/lock"
}
select_txn() {
  id=$1
  case "$id" in txn.*) suffix=${id#txn.} ;; *) usage ;; esac
  case "$suffix" in ''|*[!a-zA-Z0-9]*) usage ;; esac
  txn="$state_dir/$id"
  [ -d "$txn" ] && [ ! -L "$txn" ] || die "Unknown role transaction: $id"
  profile=legacy-role
  if [ -f "$txn/profile" ]; then
    read -r profile < "$txn/profile" || die "Unreadable transaction profile"
  fi
  select_config_set "$profile" || die "Unknown transaction profile"
}
write_record() {
  printf '%s\n' "$2" >"$1.new" && mv -f "$1.new" "$1"
}
phase() { cat "$txn/phase"; }
set_phase() { write_record "$txn/phase" "$1"; }
is_active() { [ -f "$state_dir/active" ] && [ "$(cat "$state_dir/active")" = "$id" ]; }
before_deadline() {
  stamp=$(now) && deadline=$(cat "$txn/deadline") && [ "$stamp" -lt "$deadline" ]
}
finish() {
  set_phase "$1" && rm -f "$state_dir/active"
}
no_pending_uci() {
  pending=$(uci changes) && [ -z "$pending" ]
}
originals_unchanged() {
  for cfg in $config_inputs; do
    [ ! -L "$config_dir/$cfg" ] && cmp -s "$txn/original/$cfg" "$config_dir/$cfg" ||
      return 1
  done
}
install_files() (
  source=$1
  failed=0
  for cfg in $configs; do
    # Same-filesystem rename avoids a partially written config on interruption.
    tmp=$(mktemp "$config_dir/.r15-$cfg.XXXXXX") || { failed=1; continue; }
    if ! cp -p "$source/$cfg" "$tmp" || ! mv -f "$tmp" "$config_dir/$cfg"; then
      rm -f "$tmp"
      failed=1
    fi
  done
  [ "$failed" -eq 0 ]
)
reload_step() {
  # Don't let a daemon inherit the transaction lock or hang the watchdog forever.
  if ! timeout -k 3 15 "$@" 9>&-; then
    printf 'Reload failed: %s\n' "$*" >&2
    return 1
  fi
}
reload_role() (
  failed=0
  if [ "$profile" = usteer-roaming ]; then
    reload_step wifi reload || failed=1
    reload_step /etc/init.d/usteer restart || failed=1
    [ "$failed" -eq 0 ]
    return
  fi
  reload_step /etc/init.d/network reload || failed=1
  reload_step wifi reload || failed=1
  reload_step /etc/init.d/dnsmasq restart || failed=1
  reload_step /etc/init.d/odhcpd restart || failed=1
  reload_step /etc/init.d/firewall restart || failed=1
  [ "$failed" -eq 0 ]
)
rollback_locked() {
  case "$(phase)" in
    staged) finish cancelled; return ;;
    applying|pending|rollback-failed) ;;
    *) return 1 ;;
  esac
  if install_files "$txn/original" && reload_role; then
    finish rolled-back
  else
    set_phase rollback-failed || :
    echo "Rollback incomplete; inspect the transaction log and retry --rollback." >&2
    return 1
  fi
}
apply_locked() {
  is_active && [ "$(phase)" = staged ] || return 0
  if ! before_deadline || ! no_pending_uci || ! originals_unchanged ||
     { [ "$profile" = usteer-roaming ] && ! ft_service_ready; }; then
    echo "Expired transaction, pending UCI changes, or changed live config; nothing applied." >&2
    finish rejected
    return
  fi
  set_phase applying || return 1
  if install_files "$txn/staged" && reload_role && before_deadline; then
    set_phase pending
  else
    echo "Apply failed or ran past the confirmation deadline; restoring the previous role." >&2
    rollback_locked
  fi
}
ft_service_ready() {
  /etc/init.d/usteer enabled 9>&- && /etc/init.d/usteer running 9>&-
}
staged_uci() {
  uci -c "$txn/staged" -C "$txn/override" -t "$txn/delta" "$@"
}
prepare() (
  mkdir "$txn/original" "$txn/staged" "$txn/override" "$txn/delta"
  for cfg in $config_inputs; do
    [ -f "$config_dir/$cfg" ] && [ ! -L "$config_dir/$cfg" ] ||
      die "Expected an ordinary OpenWrt config file: $cfg"
    cp -p "$config_dir/$cfg" "$txn/original/$cfg"
    cp -p "$txn/original/$cfg" "$txn/staged/$cfg"
  done
  staged_uci -X show network >"$txn/network-index"
  bridge=$(sed -n "s/^network\.\([^.=]*\)\.name='br-lan'$/\1/p" "$txn/network-index")
  case "$bridge" in ''|*[!a-zA-Z0-9_]*) die "Expected one identifiable br-lan section" ;; esac
  [ "$(staged_uci -q get "network.$bridge")" = device ] &&
    [ "$(staged_uci -q get "network.$bridge.type")" = bridge ] ||
    die "br-lan is not a bridge device"

  # shellcheck disable=SC1090,SC1091
  . "$script_dir/role-ownership.sh"
  role_preflight "$bridge" || die "Unsafe role ownership; live configuration unchanged"

  for section in network.lan network.wan network.wan6 network.wan_vlan dhcp.lan wireless.wwan_wds; do
    if staged_uci -q get "$section" >/dev/null; then staged_uci delete "$section"; fi
  done
  case "$profile" in
    router-*) ;; # Keep existing LAN APs when switching among routed uplinks.
    *) for section in wireless.ap_lan wireless.ap5 wireless.ap24; do
         if staged_uci -q get "$section" >/dev/null; then staged_uci delete "$section"; fi
       done ;;
  esac
  if staged_uci -q get "network.$bridge.ports" >/dev/null; then
    staged_uci delete "network.$bridge.ports"
  fi
  for port in lan1 lan2 lan3; do staged_uci add_list "network.$bridge.ports=$port"; done
  if grep -q '^set wireless' "$profile_file"; then
    "$script_dir/render-radio-profile.sh" "$profile_file" >"$txn/rendered"
  else
    cp "$profile_file" "$txn/rendered"
  fi
  sh "$script_dir/render-bridge-profile.sh" "$bridge" "$txn/rendered" >"$txn/commands"
  # The pinned uci batch command can return zero even when individual commands fail.
  awk '/^[[:space:]]*(#|$)/ {next}
       !/^(set|add_list|delete) (network|wireless|dhcp)\./ {exit 1}' "$txn/commands" ||
    die "Unsupported command in role profile"
  if ! staged_uci batch <"$txn/commands" >"$txn/batch.out" 2>"$txn/batch.err" ||
    [ -s "$txn/batch.err" ]; then
    die "Invalid role commands; inspect private staging diagnostics in $txn"
  fi
  case "$profile" in
    router-*) staged_uci set dhcp.lan=dhcp
              staged_uci set dhcp.lan.interface=lan
              staged_uci set dhcp.lan.start=100
              staged_uci set dhcp.lan.limit=150
              staged_uci set dhcp.lan.leasetime=12h
              staged_uci set dhcp.lan.dhcpv4=server
              staged_uci set dhcp.lan.ignore=0
              staged_uci set dhcp.lan.ra=server
              staged_uci set dhcp.lan.dhcpv6=server
              staged_uci set dhcp.lan.ndp=disabled ;;
  esac
  for cfg in $configs; do
    staged_uci commit "$cfg"
    staged_uci export "$cfg" >/dev/null
  done
  role_preflight "$bridge" && role_validate "$bridge" ||
    die "Staged role conflicts with the preserved configuration; nothing applied"
  cmp -s "$txn/original/firewall" "$txn/staged/firewall" ||
    die "Role must not mutate firewall policy"
  if [ "$profile" = wireless-repeater-wds ]; then
    # shellcheck disable=SC1090,SC1091
    . "$script_dir/wds-role.sh"
    r15_wds_validate staged_uci >/dev/null || die "Unsafe staged WDS topology; nothing applied"
  elif [ "$profile" = router-vlan-pppoe-ipv6 ]; then
    # shellcheck disable=SC1090,SC1091
    . "$script_dir/router-role.sh"
    r15_pppoe_vlan_device staged_uci >/dev/null ||
      die "Invalid tagged PPPoE WAN: require wan.VID (1–4094) over wan with IPv6 alias @wan"
  fi
  no_pending_uci && originals_unchanged ||
    die "Live UCI changed during preparation; nothing applied"
)
case "${1:-}" in
  --status|--confirm|--rollback|--apply-worker|--watchdog)
    action=$1
    case "$action" in --watchdog) [ "$#" -eq 3 ] || usage ;; *) [ "$#" -eq 2 ] || usage ;; esac
    root_state
    select_txn "$2"
    if [ "$action" = --status ]; then
      printf '%s: %s\nLog: %s\n' "$id" "$(phase)" "$txn/log"
      exit 0
    fi
    if [ "$action" = --watchdog ]; then
      validate_timeout "$3" || usage
      stamp=$(now)
      write_record "$txn/deadline" "$((stamp + $3))"
      sleep "$3"
    fi
    open_lock
    flock 9 || die "Cannot lock role transactions"
    if ! is_active; then
      case "$action" in --watchdog|--apply-worker) exit 0 ;; esac
      die "Not the active transaction: $id"
    fi
    case "$action" in
      --confirm)
        [ "$(phase)" = pending ] && before_deadline ||
          die "Transaction is not awaiting confirmation or has already expired"
        finish confirmed
        echo "Confirmed $id"
        ;;
      --rollback|--watchdog)
        rollback_locked >>"$txn/log" 2>&1 ||
          die "Rollback incomplete for $id; inspect $txn/log"
        echo "$id: $(phase)"
        ;;
      --apply-worker) apply_locked ;;
    esac
    exit
    ;;
esac

[ "$#" -ge 1 ] || usage
profile=$1
mode=--dry-run
show_secrets=0
rollback_timeout=180
profile_override=
shift
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run|--apply) mode=$1; shift ;;
    --show-secrets) show_secrets=1; shift ;;
    --profile-file) [ "$#" -ge 2 ] || usage; profile_override=$2; shift 2 ;;
    --rollback-timeout) [ "$#" -ge 2 ] || usage; rollback_timeout=$2; shift 2 ;;
    *) usage ;;
  esac
done
validate_timeout "$rollback_timeout" || die "Rollback timeout must be an integer from 60 to 900 seconds"
[ "$profile" != legacy-role ] && select_config_set "$profile" || usage
if [ "$profile" = usteer-roaming ]; then
  profile_file="${profile_override:-$script_dir/usteer-roaming.uci}"
  if [ "$mode" = --apply ]; then
    [ -n "$profile_override" ] && [ -f "$profile_file" ] && [ ! -L "$profile_file" ] &&
      [ "$(stat -c '%u:%a' "$profile_file")" = '0:600' ] ||
      die "Use --profile-file with a separate root-owned mode 0600 FT configuration"
  fi
else
  [ -z "$profile_override" ] || usage
  profile_file="$script_dir/profiles/$profile.uci"
fi
[ -r "$profile_file" ] || die "Missing profile: $profile_file"
if grep -Eq 'CHANGE_ME|UPSTREAM_SSID|LOCAL_AP_SSID|REPLACE_WITH_|testuser|replace-me|192\.0\.2\.' "$profile_file"; then
  echo "Profile contains placeholders; replace them before applying." >&2
  [ "$mode" = --dry-run ] || exit 1
fi
if [ "$mode" = --dry-run ]; then
  if [ "$show_secrets" -eq 1 ]; then
    cat "$profile_file"
  else
    sed -E "s/^((set|add_list) [^=]*(key|password|secret|r0kh|r1kh)[^=]*=).*/\\1'<REDACTED>'/" "$profile_file"
  fi
  echo "Review this UCI bundle before requesting --apply." >&2
  exit 0
fi
root_state
for tool in uci setsid timeout cmp; do
  command -v "$tool" >/dev/null 2>&1 || die "Missing $tool"
done
open_lock
flock -n 9 || die "Another role operation holds the lock; retry status later"
[ ! -e "$state_dir/active" ] || die "Resolve the active role transaction first: $(cat "$state_dir/active")"
no_pending_uci || die "Commit or revert pending UCI changes first"
txn=$(mktemp -d "$state_dir/txn.XXXXXX")
id=${txn##*/}
if [ "$profile" = usteer-roaming ]; then
  ft_service_ready || die "FT apply requires an already enabled and running usteer service"
  . "$script_dir/roaming-profile.sh"
  prepare_ft || die "Unsafe FT roaming profile; live configuration unchanged"
else
  prepare
fi
write_record "$txn/profile" "$profile"
set_phase staged
write_record "$state_dir/active" "$id"
setsid /bin/sh "$self" --watchdog "$id" "$rollback_timeout" 9>&- </dev/null >>"$txn/log" 2>&1 &
i=0
while [ ! -s "$txn/deadline" ] && [ "$i" -lt 5 ]; do
  sleep 1
  i=$((i + 1))
done
if [ ! -s "$txn/deadline" ]; then
  finish cancelled
  die "Rollback watchdog did not arm; live configuration unchanged"
fi
printf 'Rollback armed for %s seconds. Transaction: %s\n' "$rollback_timeout" "$id"
printf 'After a fresh management connection: %s --status %s; %s --confirm %s\n' "$0" "$id" "$0" "$id"
printf 'Manual rollback: %s --rollback %s\n' "$0" "$id"
setsid /bin/sh "$self" --apply-worker "$id" 9>&- </dev/null >>"$txn/log" 2>&1 &
