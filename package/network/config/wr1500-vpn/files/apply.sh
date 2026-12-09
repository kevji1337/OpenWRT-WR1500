#!/bin/sh
# WR1500 Unified WireGuard Split-Tunneling, Split-DNS & Fail-Closed Kill Switch Engine.
# POSIX /bin/sh compatible (OpenWrt BusyBox ash + Ubuntu dash/sh).
# Never flushes table inet wr1500_vpn_ks on error or service stop in split/full modes.

set -u

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname "$0")" && pwd)
PUNYCODE_AWK="${SCRIPT_DIR}/punycode.awk"
RUN_DIR="/var/run/wr1500-vpn"
TMP_DIR="/tmp/wr1500-vpn"
DNSMASQ_OUT="/tmp/dnsmasq.d/wr1500-vpn.conf"
NO_DNSMASQ_RELOAD=0
SKIP_IP_ROUTE=0
DRY_RUN=0
ENV_FILE=""
RULES_TSV=""
ACTION="apply"

usage() {
	cat <<'EOF'
Usage: apply.sh <apply|validate|hotplug|status-vars> [options]
  --env-file <path>      Read configuration variables instead of UCI
  --rules-tsv <path>     Read rule rows (id|enabled|priority|action|type|value|proto|dport|src_ip|src_mac|comment)
  --run-dir <dir>        Runtime state directory (default /var/run/wr1500-vpn)
  --dnsmasq-out <path>   Generated dnsmasq split-DNS fragment
  --no-dnsmasq-reload    Do not SIGHUP/restart dnsmasq after writing config
  --skip-ip-route        Do not modify ip rule / route tables (syntax/nft test)
  --dry-run              Validate and generate candidate configs without applying
EOF
}

if [ $# -ge 1 ]; then
	case "$1" in
		apply|validate|hotplug)
			ACTION="$1"
			shift
			;;
		-h|--help)
			usage
			exit 0
			;;
	esac
fi

# Hotplug args if passed positionally: hotplug <iface> <dev> <event>
HP_IFACE=""
HP_DEV=""
if [ "$ACTION" = "hotplug" ] && [ $# -ge 3 ] && [ "${1#--}" = "$1" ]; then
	HP_IFACE="$1"
	HP_DEV="$2"
	shift 3
fi

while [ $# -gt 0 ]; do
	case "$1" in
		--env-file) ENV_FILE="$2"; shift 2 ;;
		--rules-tsv) RULES_TSV="$2"; shift 2 ;;
		--run-dir) RUN_DIR="$2"; TMP_DIR="$2/tmp"; shift 2 ;;
		--dnsmasq-out) DNSMASQ_OUT="$2"; shift 2 ;;
		--no-dnsmasq-reload) NO_DNSMASQ_RELOAD=1; shift ;;
		--skip-ip-route) SKIP_IP_ROUTE=1; shift ;;
		--dry-run) DRY_RUN=1; shift ;;
		*) echo "Unknown argument: $1" >&2; exit 2 ;;
	esac
done

mkdir -p "$RUN_DIR" "$TMP_DIR" "$(dirname "$DNSMASQ_OUT")"

AWK_BIN="awk"
if awk --version 2>/dev/null | grep -qi "gnu awk"; then
	AWK_BIN="awk -b"
fi

log_err() {
	printf '%s\n' "$1" > "$RUN_DIR/last_error"
	echo "wr1500-vpn ERROR: $1" >&2
}

clear_err() {
	: > "$RUN_DIR/last_error"
}

is_uint() {
	case "$1" in
		''|*[!0-9]*) return 1 ;;
		*) return 0 ;;
	esac
}

valid_ipv4_cidr() {
	printf '%s' "$1" | grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}(/([0-9]|[12][0-9]|3[0-2]))?$' || return 1
	ip_part="${1%%/*}"
	IFS=. read -r o1 o2 o3 o4 <<EOF
$ip_part
EOF
	for o in "$o1" "$o2" "$o3" "$o4"; do
		[ "$o" -le 255 ] 2>/dev/null || return 1
	done
	return 0
}

is_unsafe_direct_ipv4() {
	# Reject broad / local / non-public CIDRs as DIRECT WAN egress allowances
	cidr="$1"
	ip_part="${cidr%%/*}"
	mask="32"
	case "$cidr" in */*) mask="${cidr##*/}" ;; esac
	[ "$mask" -lt 8 ] && return 0
	case "$ip_part" in
		0.*|10.*|127.*|169.254.*|192.168.*|26.*) return 0 ;;
		100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*) return 0 ;;
		172.1[6-9].*|172.2[0-9].*|172.3[01].*) return 0 ;;
		224.*|239.*|240.*|255.*) return 0 ;;
	esac
	return 1
}

valid_ipv6_cidr() {
	printf '%s' "$1" | grep -Eq '^[0-9a-fA-F:]+(/([0-9]|[1-9][0-9]|1[01][0-9]|12[0-8]))?$'
}

is_unsafe_direct_ipv6() {
	cidr="$1"
	mask="128"
	case "$cidr" in */*) mask="${cidr##*/}" ;; esac
	[ "$mask" -lt 16 ] && return 0
	case "$cidr" in
		::/0|::|fe80:*|fc00:*|fd*|ff*) return 0 ;;
	esac
	return 1
}

valid_mac() {
	printf '%s' "$1" | grep -Eqi '^([0-9a-f]{2}:){5}[0-9a-f]{2}$'
}

valid_port_spec() {
	# Accepts 443, 80,443, or 1000-2000
	spec="$1"
	[ -n "$spec" ] || return 1
	old_ifs="$IFS"
	IFS=','
	for tok in $spec; do
		case "$tok" in
			*-*)
				p1="${tok%%-*}"
				p2="${tok##*-}"
				is_uint "$p1" && is_uint "$p2" && [ "$p1" -ge 1 ] && [ "$p2" -le 65535 ] && [ "$p1" -le "$p2" ] || { IFS="$old_ifs"; return 1; }
				;;
			*)
				is_uint "$tok" && [ "$tok" -ge 1 ] && [ "$tok" -le 65535 ] || { IFS="$old_ifs"; return 1; }
				;;
		esac
	done
	IFS="$old_ifs"
	return 0
}

nft_port_expr() {
	spec="$1"
	case "$spec" in
		*,*) printf '{ %s }' "$spec" ;;
		*) printf '%s' "$spec" ;;
	esac
}

punycode_domain() {
	printf '%s\n' "$1" | LC_ALL=C $AWK_BIN -f "$PUNYCODE_AWK"
}

# Defaults
ENABLED="0"
MODE="split"
WG_IF="wg0"
WAN_IF="wan"
WAN_DEVS=""
WAN_GW4=""
VPN_DNS=""
DIRECT_DNS=""
WG_ENDPOINTS=""
DNS_INTERCEPT="1"
BLOCK_DOT_DOQ="1"
BLOCK_IPV6_WAN="1"
BLOCK_KNOWN_DOH="0"
DNS_TIMEOUT="4h"
MAX_DNS_ENTRIES="4096"
LAN_IF="br-lan"
LAN_NET4="192.168.1.0/24"

load_uci_config() {
	ENABLED=$(uci -q get wr1500_vpn.main.enabled || echo "0")
	MODE=$(uci -q get wr1500_vpn.main.mode || echo "split")
	WG_IF=$(uci -q get wr1500_vpn.main.wg_interface || echo "wg0")
	WAN_IF=$(uci -q get wr1500_vpn.main.wan_interface || echo "wan")
	VPN_DNS=$(uci -q get wr1500_vpn.main.vpn_dns || echo "")
	DIRECT_DNS=$(uci -q get wr1500_vpn.main.direct_dns || echo "")
	DNS_INTERCEPT=$(uci -q get wr1500_vpn.main.dns_intercept || echo "1")
	BLOCK_DOT_DOQ=$(uci -q get wr1500_vpn.main.block_dot_doq || echo "1")
	BLOCK_IPV6_WAN=$(uci -q get wr1500_vpn.main.block_ipv6_wan || echo "1")
	BLOCK_KNOWN_DOH=$(uci -q get wr1500_vpn.main.block_known_doh || echo "0")
	DNS_TIMEOUT=$(uci -q get wr1500_vpn.main.dns_set_timeout || echo "4h")
	MAX_DNS_ENTRIES=$(uci -q get wr1500_vpn.main.max_dns_entries || echo "4096")
	LAN_IF=$(uci -q get network.lan.device || echo "br-lan")
	lan_knet=$(ip -4 route show dev "$LAN_IF" proto kernel scope link 2>/dev/null | awk '{print $1; exit}')
	[ -n "$lan_knet" ] && LAN_NET4="$lan_knet"

	# Discover dynamic WAN devs: include static UCI device + pppoe-<wan> + live ubus l3_device
	uci_wan_dev=$(uci -q get "network.${WAN_IF}.device" || echo "")
	WAN_DEVS="${WAN_IF} pppoe-${WAN_IF}"
	[ -n "$uci_wan_dev" ] && WAN_DEVS="$WAN_DEVS $uci_wan_dev"
	if command -v ubus >/dev/null 2>&1; then
		wstat=$(ubus call "network.interface.${WAN_IF}" status 2>/dev/null || true)
		if [ -n "$wstat" ]; then
			l3=$(printf '%s' "$wstat" | jsonfilter -e '@.l3_device' 2>/dev/null || true)
			dev=$(printf '%s' "$wstat" | jsonfilter -e '@.device' 2>/dev/null || true)
			gw=$(printf '%s' "$wstat" | jsonfilter -e '@.route[0].nexthop' 2>/dev/null || true)
			[ -n "$l3" ] && WAN_DEVS="$WAN_DEVS $l3"
			[ -n "$dev" ] && WAN_DEVS="$WAN_DEVS $dev"
			[ -n "$gw" ] && WAN_GW4="$gw"
		fi
	fi

	# Extract WireGuard peer endpoints from UCI (and live `wg show`)
	WG_ENDPOINTS=""
	for psec in $(uci -q show network | sed -n "s/^network\.\([^.=]*\)=wireguard_${WG_IF}$/\1/p"); do
		eh=$(uci -q get "network.${psec}.endpoint_host" || echo "")
		ep=$(uci -q get "network.${psec}.endpoint_port" || echo "51820")
		if [ -n "$eh" ] && valid_ipv4_cidr "$eh"; then
			WG_ENDPOINTS="$WG_ENDPOINTS ${eh}:${ep}"
		fi
	done
	if command -v wg >/dev/null 2>&1; then
		for wgep in $(wg show "$WG_IF" endpoints 2>/dev/null | awk '{print $2}'); do
			case "$wgep" in
				*.*.*.*:*)
					WG_ENDPOINTS="$WG_ENDPOINTS $wgep"
					;;
			esac
		done
	fi

	# Dump UCI wr1500_vpn rules into TSV
	GEN_TSV="$TMP_DIR/uci_rules.tsv"
	: > "$GEN_TSV"
	for rsec in $(uci -q show wr1500_vpn | sed -n 's/^wr1500_vpn\.\([^.=]*\)=rule$/\1/p'); do
		ren=$(uci -q get "wr1500_vpn.${rsec}.enabled" || echo "1")
		rprio=$(uci -q get "wr1500_vpn.${rsec}.priority" || echo "100")
		ract=$(uci -q get "wr1500_vpn.${rsec}.action" || echo "direct")
		rtype=$(uci -q get "wr1500_vpn.${rsec}.type" || echo "")
		rval=$(uci -q get "wr1500_vpn.${rsec}.value" || echo "")
		rproto=$(uci -q get "wr1500_vpn.${rsec}.proto" || echo "any")
		rdport=$(uci -q get "wr1500_vpn.${rsec}.dport" || echo "")
		rsrc=$(uci -q get "wr1500_vpn.${rsec}.src_ip" || echo "")
		rmac=$(uci -q get "wr1500_vpn.${rsec}.src_mac" || echo "")
		rcmt=$(uci -q get "wr1500_vpn.${rsec}.comment" || echo "")
		printf '%s|%s|%s|%s|%s|%s|%s|%s|%s|%s|%s\n' \
			"$rsec" "$ren" "$rprio" "$ract" "$rtype" "$rval" "$rproto" "$rdport" "$rsrc" "$rmac" "$rcmt" >> "$GEN_TSV"
	done
	RULES_TSV="$GEN_TSV"
}

if [ -n "$ENV_FILE" ]; then
	# shellcheck disable=SC1090
	. "$ENV_FILE"
else
	load_uci_config
fi

if [ "$ACTION" = "hotplug" ]; then
	# Ignore unrelated interfaces unless wan/wg
	[ -n "$HP_IFACE" ] && [ "$HP_IFACE" != "$WAN_IF" ] && [ "$HP_IFACE" != "$WG_IF" ] && exit 0
	[ -n "$HP_DEV" ] && [ "$HP_IFACE" = "$WAN_IF" ] && WAN_DEVS="$WAN_DEVS $HP_DEV"
fi

# Validate top-level globals
case "$MODE" in
	split|full|direct) ;;
	*) log_err "Invalid mode '$MODE' (expected split|full|direct)"; exit 1 ;;
esac

# Deduplicate WAN_DEVS cleanly
WAN_DEVS_CLEAN=""
for d in $WAN_DEVS; do
	[ -n "$d" ] || continue
	case " $WAN_DEVS_CLEAN " in
		*" $d "*) ;;
		*) WAN_DEVS_CLEAN="$WAN_DEVS_CLEAN $d" ;;
	esac
done
[ -n "$WAN_DEVS_CLEAN" ] || WAN_DEVS_CLEAN="wan pppoe-wan"

# Validate and sort rules deterministically by priority (numeric asc)
SORTED_TSV="$TMP_DIR/sorted_rules.tsv"
NORM_TSV="$TMP_DIR/norm_rules.tsv"
CONFLICTS_FILE="$RUN_DIR/conflicts.txt"
: > "$NORM_TSV"
: > "$CONFLICTS_FILE"

if [ -n "$RULES_TSV" ] && [ -f "$RULES_TSV" ]; then
	idx=0
	while IFS='|' read -r rid ren rprio ract rtype rval rproto rdport rsrc rmac rcmt || [ -n "${rid:-}" ]; do
		case "${rid:-}" in ''|\#*) continue ;; esac
		idx=$((idx + 1))
		[ -n "${ren:-}" ] || ren="1"
		[ "$ren" = "0" ] && continue

		if ! is_uint "$rprio" || [ "$rprio" -lt 1 ] || [ "$rprio" -gt 65535 ]; then
			log_err "Rule '$rid': invalid priority '$rprio'"
			exit 1
		fi
		case "$ract" in
			direct|vpn|block) ;;
			*) log_err "Rule '$rid': invalid action '$ract'"; exit 1 ;;
		esac
		[ -n "${rproto:-}" ] || rproto="any"
		case "$rproto" in
			any|tcp|udp|icmp|quic) ;;
			*) log_err "Rule '$rid': invalid proto '$rproto'"; exit 1 ;;
		esac
		if [ -n "${rdport:-}" ] && ! valid_port_spec "$rdport"; then
			log_err "Rule '$rid': invalid dport '$rdport'"
			exit 1
		fi
		if [ -n "${rsrc:-}" ] && ! valid_ipv4_cidr "$rsrc"; then
			log_err "Rule '$rid': invalid src_ip '$rsrc'"
			exit 1
		fi
		if [ -n "${rmac:-}" ]; then
			if ! valid_mac "$rmac"; then
				log_err "Rule '$rid': invalid src_mac '$rmac'"
				exit 1
			fi
			rmac=$(printf '%s' "$rmac" | tr 'A-F' 'a-f')
		fi

		norm_val="$rval"
		case "$rtype" in
			domain|domain_suffix|tld)
				norm_val=$(punycode_domain "$rval")
				if [ "$norm_val" = "INVALID" ] || [ -z "$norm_val" ]; then
					log_err "Rule '$rid': invalid domain/IDN '$rval'"
					exit 1
				fi
				;;
			ipv4)
				if ! valid_ipv4_cidr "$rval"; then
					log_err "Rule '$rid': invalid IPv4 CIDR '$rval'"
					exit 1
				fi
				if [ "$ract" = "direct" ] && is_unsafe_direct_ipv4 "$rval"; then
					log_err "Rule '$rid': unsafe local/broad CIDR '$rval' forbidden as DIRECT WAN rule"
					exit 1
				fi
				;;
			ipv6)
				if ! valid_ipv6_cidr "$rval"; then
					log_err "Rule '$rid': invalid IPv6 CIDR '$rval'"
					exit 1
				fi
				if [ "$ract" = "direct" ] && is_unsafe_direct_ipv6 "$rval"; then
					log_err "Rule '$rid': unsafe IPv6 CIDR '$rval' forbidden as DIRECT WAN rule"
					exit 1
				fi
				;;
			src_ip)
				if ! valid_ipv4_cidr "$rval"; then
					log_err "Rule '$rid': invalid src_ip '$rval'"
					exit 1
				fi
				rsrc="$rval"
				;;
			src_mac|device)
				if valid_mac "$rval"; then
					rmac=$(printf '%s' "$rval" | tr 'A-F' 'a-f')
				elif valid_ipv4_cidr "$rval"; then
					rsrc="$rval"
				elif [ "$rtype" = "device" ] && command -v uci >/dev/null 2>&1; then
					# Look up static DHCP lease by hostname
					resolved_mac=""
					for hsec in $(uci -q show dhcp | sed -n 's/^dhcp\.\([^.=]*\)=host$/\1/p'); do
						hname=$(uci -q get "dhcp.${hsec}.name" || echo "")
						if [ "$hname" = "$rval" ]; then
							resolved_mac=$(uci -q get "dhcp.${hsec}.mac" || echo "")
							resolved_ip=$(uci -q get "dhcp.${hsec}.ip" || echo "")
							break
						fi
					done
					if [ -n "$resolved_mac" ] && valid_mac "$resolved_mac"; then
						rmac=$(printf '%s' "$resolved_mac" | tr 'A-F' 'a-f')
					elif [ -n "${resolved_ip:-}" ] && valid_ipv4_cidr "$resolved_ip"; then
						rsrc="$resolved_ip"
					else
						log_err "Rule '$rid': unknown device '$rval'"
						exit 1
					fi
				else
					log_err "Rule '$rid': invalid MAC/IP/device '$rval'"
					exit 1
				fi
				;;
			dport)
				if ! valid_port_spec "$rval"; then
					log_err "Rule '$rid': invalid dport '$rval'"
					exit 1
				fi
				rdport="$rval"
				;;
			proto)
				case "$rval" in
					tcp|udp|icmp|quic) rproto="$rval" ;;
					*) log_err "Rule '$rid': invalid proto '$rval'"; exit 1 ;;
				esac
				;;
			*)
				log_err "Rule '$rid': unsupported type '$rtype'"
				exit 1
				;;
		esac

		if [ "$rproto" = "quic" ]; then
			rproto="udp"
			[ -n "$rdport" ] || rdport="443"
		fi
		if [ -n "$rdport" ] && [ "$rproto" = "icmp" ]; then
			log_err "Rule '$rid': dport cannot be combined with icmp"
			exit 1
		fi

		printf '%05d|%d|%s|%s|%s|%s|%s|%s|%s|%s\n' \
			"$rprio" "$idx" "$rid" "$ract" "$rtype" "$norm_val" "$rproto" "$rdport" "$rsrc" "$rmac" >> "$NORM_TSV"
	done < "$RULES_TSV"
fi

sort -t '|' -k1,1 -k2,2n "$NORM_TSV" > "$SORTED_TSV"

# Conflict detection (duplicate type+value with conflicting actions)
awk -F'|' '
{
	key = $5 "::" $6 "::" $7 "::" $8 "::" $9 "::" $10
	if (key in seen_act && seen_act[key] != $4) {
		printf "CONFLICT: rule %s (prio %d, %s) conflicts with %s (prio %d, %s) on %s=%s\n",
			$3, $1+0, $4, seen_id[key], seen_prio[key]+0, seen_act[key], $5, $6
	}
	if (!(key in seen_act)) {
		seen_act[key] = $4
		seen_id[key] = $3
		seen_prio[key] = $1
	}
}
' "$SORTED_TSV" > "$CONFLICTS_FILE"

# Build candidate nftables ruleset & dnsmasq split-DNS fragment
NFT_NEW="$TMP_DIR/ruleset.nft.new"
DNS_NEW="$TMP_DIR/dnsmasq.conf.new"

emit_if_set() {
	first=1
	for item in $1; do
		if [ "$first" -eq 1 ]; then
			printf '"%s"' "$item"
			first=0
		else
			printf ', "%s"' "$item"
		fi
	done
}

# Build nftables rule expressions for a normalized row
# mode_scope: "l3" (forward/output/prerouting without ether on output) or "no_ether"
build_rule_match() {
	_idx="$1"; _type="$2"; _val="$3"; _proto="$4"; _dport="$5"; _src="$6"; _mac="$7"; _scope="$8"
	_expr=""
	[ -n "$_src" ] && _expr="$_expr ip saddr $_src"
	if [ -n "$_mac" ] && [ "$_scope" != "no_ether" ]; then
		_expr="$_expr ether saddr $_mac"
	elif [ -n "$_mac" ] && [ "$_scope" = "no_ether" ]; then
		# MAC rules apply to forwarded LAN clients only, never router output
		printf ''
		return 1
	fi

	case "$_type" in
		domain|domain_suffix|tld) _expr="$_expr ip daddr @dns_r_${_idx}_v4" ;;
		ipv4) _expr="$_expr ip daddr $_val" ;;
		ipv6) _expr="$_expr ip6 daddr $_val" ;;
	esac

	if [ -n "$_dport" ]; then
		_pexpr=$(nft_port_expr "$_dport")
		case "$_proto" in
			tcp|udp) _expr="$_expr $_proto dport $_pexpr" ;;
			any) _expr="$_expr meta l4proto { tcp, udp } th dport $_pexpr" ;;
		esac
	elif [ "$_proto" != "any" ]; then
		_expr="$_expr meta l4proto $_proto"
	fi
	[ -n "$_expr" ] || return 1
	printf '%s' "$_expr"
	return 0
}

{
	printf 'table inet wr1500_vpn_ks {}\n'
	printf 'flush table inet wr1500_vpn_ks\n\n'
	printf 'table inet wr1500_vpn_ks {\n'

	printf '\tset wan_devs {\n\t\ttype ifname\n\t\telements = { '
	emit_if_set "$WAN_DEVS_CLEAN"
	printf ' }\n\t}\n'

	printf '\tset lan_nets4 {\n\t\ttype ipv4_addr\n\t\tflags interval\n'
	printf '\t\telements = { %s, 169.254.0.0/16, 224.0.0.0/4, 255.255.255.255/32 }\n\t}\n' "${LAN_NET4:-192.168.1.0/24}"

	# Non-public ranges must NEVER leak out WAN even if user tries broad rules
	printf '\tset reserved_nonpublic4 {\n\t\ttype ipv4_addr\n\t\tflags interval\n'
	printf '\t\telements = { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 100.64.0.0/10, 169.254.0.0/16, 26.0.0.0/8 }\n\t}\n'

	printf '\tset wg_endpoints_v4 {\n\t\ttype ipv4_addr . inet_service\n'
	ep_elems=""
	for ep in $WG_ENDPOINTS; do
		eh="${ep%%:*}"
		eport="${ep##*:}"
		if valid_ipv4_cidr "$eh" && is_uint "$eport"; then
			ep_elems="${ep_elems:+$ep_elems, }${eh} . ${eport}"
		fi
	done
	[ -n "$ep_elems" ] && printf '\t\telements = { %s }\n' "$ep_elems"
	printf '\t}\n'

	printf '\tset direct_dns_v4 {\n\t\ttype ipv4_addr\n'
	if [ -n "$DIRECT_DNS" ] && valid_ipv4_cidr "$DIRECT_DNS"; then
		printf '\t\telements = { %s }\n' "$DIRECT_DNS"
	fi
	printf '\t}\n'

	printf '\tset vpn_dns_v4_up {\n\t\ttype ipv4_addr\n'
	if [ -n "$VPN_DNS" ] && valid_ipv4_cidr "$VPN_DNS"; then
		printf '\t\telements = { %s }\n' "$VPN_DNS"
	fi
	printf '\t}\n'

	printf '\tset known_doh_v4 {\n\t\ttype ipv4_addr\n'
	printf '\t\telements = { 1.1.1.1, 1.0.0.1, 8.8.8.8, 8.8.4.4, 9.9.9.9, 149.112.112.112 }\n\t}\n'

	# Dynamic nftset for every active domain / domain_suffix / tld rule
	while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
		case "$_type" in
			domain|domain_suffix|tld)
				printf '\tset dns_r_%s_v4 {\n\t\ttype ipv4_addr\n\t\tflags timeout\n\t\ttimeout %s\n\t\tsize %s\n\t}\n' \
					"$_idx" "$DNS_TIMEOUT" "$MAX_DNS_ENTRIES"
				;;
		esac
	done < "$SORTED_TSV"

	# 1. DNS NAT interception (LAN :53 -> router :53)
	if [ "$ENABLED" = "1" ] && [ "$MODE" != "direct" ] && [ "$DNS_INTERCEPT" = "1" ]; then
		printf '\n\tchain dns_nat {\n\t\ttype nat hook prerouting priority dstnat - 5; policy accept;\n'
		printf '\t\tiifname != @wan_devs iifname != "%s" fib daddr type != local meta l4proto { tcp, udp } th dport 53 redirect to :53\n' "$WG_IF"
		printf '\t}\n'
	fi

	# 2. Prerouting packet classification (PBR + fwmark unified with Kill Switch)
	if [ "$ENABLED" = "1" ]; then
		printf '\n\tchain mark_prerouting {\n\t\ttype filter hook prerouting priority mangle - 5; policy accept;\n'
		printf '\t\tiifname @wan_devs return\n'
		printf '\t\tiifname "%s" return\n' "$WG_IF"
		printf '\t\tfib daddr type { local, broadcast, multicast } return\n'
		printf '\t\tip daddr @lan_nets4 return\n'
		printf '\t\tip6 daddr { fe80::/10, fc00::/7, ff00::/8 } return\n'

		while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
			[ "$MODE" = "direct" ] && [ "$_act" != "block" ] && continue
			[ "$MODE" = "full" ] && [ "$_act" = "direct" ] && continue
			mexpr=$(build_rule_match "$_idx" "$_type" "$_val" "$_proto" "$_dport" "$_src" "$_mac" "all") || continue
			case "$_act" in
				block) printf '\t\t%s meta mark set 0x00300000 return\n' "$mexpr" ;;
				vpn)   printf '\t\t%s meta mark set 0x00100000 return\n' "$mexpr" ;;
				direct) printf '\t\t%s meta mark set 0x00200000 return\n' "$mexpr" ;;
			esac
		done < "$SORTED_TSV"

		if [ "$MODE" != "direct" ]; then
			printf '\t\tmeta mark set 0x00100000\n'
		fi
		printf '\t}\n'

		# 3. Forward Guard (runs BEFORE fw4 ct state established accept!)
		printf '\n\tchain forward_guard {\n\t\ttype filter hook forward priority filter - 10; policy accept;\n'
		printf '\t\toifname "%s" tcp flags syn / syn,rst tcp option maxseg size set rt mtu\n' "$WG_IF"
		printf '\t\tiifname "%s" tcp flags syn / syn,rst tcp option maxseg size set rt mtu\n' "$WG_IF"

		# Explicit BLOCK rules enforced in ALL modes (split, full, direct)
		while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
			[ "$_act" = "block" ] || continue
			mexpr=$(build_rule_match "$_idx" "$_type" "$_val" "$_proto" "$_dport" "$_src" "$_mac" "all") || continue
			printf '\t\t%s drop\n' "$mexpr"
		done < "$SORTED_TSV"

		if [ "$MODE" != "direct" ]; then
			if [ "$BLOCK_DOT_DOQ" = "1" ]; then
				printf '\t\tiifname != @wan_devs meta l4proto { tcp, udp } th dport 853 drop\n'
			fi
			if [ "$BLOCK_KNOWN_DOH" = "1" ]; then
				printf '\t\tiifname != @wan_devs oifname != "%s" meta l4proto { tcp, udp } th dport 443 ip daddr @known_doh_v4 drop\n' "$WG_IF"
			fi
		fi
		printf '\t\toifname @wan_devs jump wan_egress_guard\n'
		printf '\t}\n'

		printf '\n\tchain wan_egress_guard {\n'
		if [ "$MODE" = "direct" ]; then
			printf '\t\treturn\n'
		else
			printf '\t\tct state invalid drop\n'
			printf '\t\tip daddr @reserved_nonpublic4 drop\n'
			if [ "$BLOCK_IPV6_WAN" = "1" ]; then
				printf '\t\tmeta nfproto ipv6 drop\n'
			fi
			if [ "$MODE" = "full" ]; then
				printf '\t\tdrop\n'
			else
				# Unified priority order in split mode: BLOCK -> VPN (drop!) -> DIRECT (return!) -> default DROP
				while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
					mexpr=$(build_rule_match "$_idx" "$_type" "$_val" "$_proto" "$_dport" "$_src" "$_mac" "all") || continue
					case "$_act" in
						block)  printf '\t\t%s drop\n' "$mexpr" ;;
						vpn)    printf '\t\t%s drop\n' "$mexpr" ;;
						direct) printf '\t\t%s return\n' "$mexpr" ;;
					esac
				done < "$SORTED_TSV"
				printf '\t\tdrop\n'
			fi
		fi
		printf '\t}\n'

		# 5. Independent Router Output Guard
		printf '\n\tchain output_guard {\n\t\ttype filter hook output priority filter - 10; policy accept;\n'
		while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
			[ "$_act" = "block" ] || continue
			mexpr=$(build_rule_match "$_idx" "$_type" "$_val" "$_proto" "$_dport" "$_src" "$_mac" "no_ether") || continue
			printf '\t\t%s drop\n' "$mexpr"
		done < "$SORTED_TSV"
		printf '\t\toifname @wan_devs jump wan_router_guard\n'
		printf '\t}\n'

		printf '\n\tchain wan_router_guard {\n'
		if [ "$MODE" = "direct" ]; then
			printf '\t\treturn\n'
		else
			printf '\t\tct state invalid drop\n'
			printf '\t\tip daddr @wg_endpoints_v4 udp dport { 1-65535 } return\n'
			# Tighter WG transport check:
			printf '\t\tmeta nfproto ipv4 ip daddr . udp dport @wg_endpoints_v4 return\n'
			printf '\t\tudp dport { 67, 68 } return\n'
			printf '\t\tip daddr @reserved_nonpublic4 drop\n'
			if [ "$BLOCK_IPV6_WAN" = "1" ]; then
				printf '\t\tmeta nfproto ipv6 drop\n'
			fi
			if [ "$MODE" = "full" ]; then
				printf '\t\tdrop\n'
			else
				if [ -n "$DIRECT_DNS" ]; then
					printf '\t\tmeta l4proto { tcp, udp } th dport 53 ip daddr @direct_dns_v4 return\n'
				fi
				while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
					mexpr=$(build_rule_match "$_idx" "$_type" "$_val" "$_proto" "$_dport" "$_src" "$_mac" "no_ether") || continue
					case "$_act" in
						block)  printf '\t\t%s drop\n' "$mexpr" ;;
						vpn)    printf '\t\t%s drop\n' "$mexpr" ;;
						direct) printf '\t\t%s return\n' "$mexpr" ;;
					esac
				done < "$SORTED_TSV"
				printf '\t\tdrop\n'
			fi
		fi
		printf '\t}\n'
	fi

	printf '}\n\n'

	# Separate IPv4-family route table: type route hook output must live in table ip
	# so ip_route_me_harder() reliably reroutes locally-originated traffic on fwmark change.
	printf 'table ip wr1500_vpn_route4 {}\n'
	printf 'flush table ip wr1500_vpn_route4\n\n'
	if [ "$ENABLED" = "1" ]; then
		printf 'table ip wr1500_vpn_route4 {\n'
		printf '\tset lan_nets4 {\n\t\ttype ipv4_addr\n\t\tflags interval\n'
		printf '\t\telements = { %s, 169.254.0.0/16, 224.0.0.0/4, 255.255.255.255/32 }\n\t}\n' "${LAN_NET4:-192.168.1.0/24}"

		printf '\tset wg_endpoints_v4 {\n\t\ttype ipv4_addr . inet_service\n'
		[ -n "$ep_elems" ] && printf '\t\telements = { %s }\n' "$ep_elems"
		printf '\t}\n'

		printf '\tset direct_dns_v4 {\n\t\ttype ipv4_addr\n'
		if [ -n "$DIRECT_DNS" ] && valid_ipv4_cidr "$DIRECT_DNS"; then
			printf '\t\telements = { %s }\n' "$DIRECT_DNS"
		fi
		printf '\t}\n'

		printf '\tset vpn_dns_v4_up {\n\t\ttype ipv4_addr\n'
		if [ -n "$VPN_DNS" ] && valid_ipv4_cidr "$VPN_DNS"; then
			printf '\t\telements = { %s }\n' "$VPN_DNS"
		fi
		printf '\t}\n'

		while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
			case "$_type" in
				domain|domain_suffix|tld)
					printf '\tset dns_r_%s_v4 {\n\t\ttype ipv4_addr\n\t\tflags timeout\n\t\ttimeout %s\n\t\tsize %s\n\t}\n' \
						"$_idx" "$DNS_TIMEOUT" "$MAX_DNS_ENTRIES"
					;;
			esac
		done < "$SORTED_TSV"

		printf '\n\tchain output_route {\n\t\ttype route hook output priority mangle - 5; policy accept;\n'
		printf '\t\toifname "lo" return\n'
		printf '\t\tfib daddr type { local, broadcast, multicast } return\n'
		printf '\t\tip daddr @lan_nets4 return\n'

		if [ "$MODE" != "direct" ]; then
			printf '\t\tip daddr . udp dport @wg_endpoints_v4 meta mark set 0x00200000 return\n'
			printf '\t\tmeta mark == 0x00200000 return\n'
			printf '\t\tudp dport { 67, 68 } meta mark set 0x00200000 return\n'
			if [ "$MODE" = "split" ] && [ -n "$DIRECT_DNS" ]; then
				printf '\t\tmeta l4proto { tcp, udp } th dport 53 ip daddr @direct_dns_v4 meta mark set 0x00200000 return\n'
			fi
			printf '\t\tmeta l4proto { tcp, udp } th dport 53 ip daddr @vpn_dns_v4_up meta mark set 0x00100000 return\n'
		fi

		while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
			[ "$MODE" = "direct" ] && [ "$_act" != "block" ] && continue
			[ "$MODE" = "full" ] && [ "$_act" = "direct" ] && continue
			[ "$_type" = "ipv6" ] && continue
			mexpr=$(build_rule_match "$_idx" "$_type" "$_val" "$_proto" "$_dport" "$_src" "$_mac" "no_ether") || continue
			case "$_act" in
				block)  printf '\t\t%s meta mark set 0x00300000 return\n' "$mexpr" ;;
				vpn)    printf '\t\t%s meta mark set 0x00100000 return\n' "$mexpr" ;;
				direct) printf '\t\t%s meta mark set 0x00200000 return\n' "$mexpr" ;;
			esac
		done < "$SORTED_TSV"

		if [ "$MODE" != "direct" ]; then
			printf '\t\tmeta mark set 0x00100000\n'
		fi
		printf '\t}\n}\n'
	fi
} > "$NFT_NEW"

# Fix redundant generic udp dport 1-65535 line in wan_router_guard
grep -v 'udp dport { 1-65535 }' "$NFT_NEW" > "${NFT_NEW}.clean" && mv "${NFT_NEW}.clean" "$NFT_NEW"

# Build candidate dnsmasq fragment
{
	printf '# Generated automatically by wr1500-vpn (mode=%s enabled=%s)\n' "$MODE" "$ENABLED"
	if [ "$ENABLED" = "1" ] && [ "$MODE" != "direct" ]; then
		printf 'no-resolv\n'
		if [ -n "$VPN_DNS" ] && valid_ipv4_cidr "$VPN_DNS"; then
			printf 'server=%s\n' "$VPN_DNS"
		fi
		if [ "$BLOCK_KNOWN_DOH" = "1" ]; then
			for doh_dom in dns.google cloudflare-dns.com mozilla.cloudflare-dns.com dns.quad9.net dns.adguard-dns.com; do
				printf 'local=/%s/\n' "$doh_dom"
			done
		fi
		if [ "$MODE" = "split" ]; then
			# Emit dnsmasq rules ordered by descending priority number (Wait: in dnsmasq,
			# more specific subdomain automatically overrides parent domain; we emit
			# nftset targets for all domain/domain_suffix/tld rules!)
			while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
				case "$_type" in
					domain|domain_suffix|tld)
						dom_clean="${_val#.}"
						case "$_act" in
							block)
								printf 'local=/%s/\n' "$dom_clean"
								printf 'nftset=/%s/4#inet#wr1500_vpn_ks#dns_r_%s_v4,4#ip#wr1500_vpn_route4#dns_r_%s_v4\n' "$dom_clean" "$_idx" "$_idx"
								;;
							vpn)
								[ -n "$VPN_DNS" ] && valid_ipv4_cidr "$VPN_DNS" && printf 'server=/%s/%s\n' "$dom_clean" "$VPN_DNS"
								printf 'nftset=/%s/4#inet#wr1500_vpn_ks#dns_r_%s_v4,4#ip#wr1500_vpn_route4#dns_r_%s_v4\n' "$dom_clean" "$_idx" "$_idx"
								;;
							direct)
								[ -n "$DIRECT_DNS" ] && valid_ipv4_cidr "$DIRECT_DNS" && printf 'server=/%s/%s\n' "$dom_clean" "$DIRECT_DNS"
								printf 'nftset=/%s/4#inet#wr1500_vpn_ks#dns_r_%s_v4,4#ip#wr1500_vpn_route4#dns_r_%s_v4\n' "$dom_clean" "$_idx" "$_idx"
								;;
						esac
						;;
				esac
			done < "$SORTED_TSV"
		fi
	fi
} > "$DNS_NEW"

# Validate candidate nftables syntax before touching live kernel state
if ! nft -c -f "$NFT_NEW" >/dev/null 2>"$TMP_DIR/nft_err.txt"; then
	err_msg=$(cat "$TMP_DIR/nft_err.txt")
	log_err "nft validation failed: $err_msg"
	exit 1
fi

if [ "$ACTION" = "validate" ] || [ "$DRY_RUN" = "1" ]; then
	cp "$NFT_NEW" "$RUN_DIR/ruleset.nft"
	cp "$DNS_NEW" "$RUN_DIR/dnsmasq.conf"
	clear_err
	echo "VALIDATE_OK mode=$MODE enabled=$ENABLED conflicts=$(wc -l < "$CONFLICTS_FILE")"
	exit 0
fi

# Atomic kernel apply
if ! nft -f "$NFT_NEW" 2>"$TMP_DIR/nft_apply_err.txt"; then
	err_msg=$(cat "$TMP_DIR/nft_apply_err.txt")
	log_err "nft apply failed: $err_msg"
	exit 1
fi

cp "$NFT_NEW" "$RUN_DIR/ruleset.nft"
mv "$DNS_NEW" "$DNSMASQ_OUT"

# Configure Linux policy routing (table 100 = VPN, table 200 = WAN)
ensure_ip_rule() {
	_pref="$1"
	shift
	ip rule show pref "$_pref" 2>/dev/null | grep -q . || ip rule add pref "$_pref" "$@" 2>/dev/null || true
}

if [ "$SKIP_IP_ROUTE" = "0" ] && command -v ip >/dev/null 2>&1; then
	# Clean dynamic IP/subnet rules (keep static fwmark/default kill-switch rules atomic during reload)
	for p in 80 85 86; do
		while ip rule del pref "$p" 2>/dev/null; do :; done
	done

	if [ "$ENABLED" = "1" ]; then
		ensure_ip_rule 90 fwmark 0x00300000/0x00300000 blackhole
	else
		while ip rule del pref 90 2>/dev/null; do :; done
	fi

	if [ "$ENABLED" = "1" ] && [ "$MODE" != "direct" ]; then
		# Preserve connected LAN, WG tunnel, and WAN gateway nexthop (/32) in main
		# before router-default VPN policy so fib_check_nh_v4_gw validates WAN gateways cleanly.
		ip rule add pref 80 to "${LAN_NET4:-192.168.1.0/24}" iif lo lookup main 2>/dev/null || true
		if [ -n "$WAN_GW4" ] && valid_ipv4_cidr "$WAN_GW4"; then
			ip rule add pref 80 to "${WAN_GW4%%/*}/32" iif lo lookup main 2>/dev/null || true
		fi
		ip -4 route show dev "$WG_IF" proto kernel scope link 2>/dev/null | awk '$1 ~ /^[0-9]+\./ {print $1}' | while read -r _wgnet; do
			ip rule add pref 80 to "$_wgnet" iif lo lookup main 2>/dev/null || true
		done
		if [ "$MODE" = "split" ]; then
			if [ -n "$DIRECT_DNS" ] && valid_ipv4_cidr "$DIRECT_DNS"; then
				ip rule add pref 85 to "$DIRECT_DNS" iif lo lookup 200 2>/dev/null || true
			fi
			while IFS='|' read -r _p _idx _rid _act _type _val _proto _dport _src _mac; do
				[ "$_type" = "ipv4" ] || continue
				[ "$_proto" = "any" ] && [ -z "$_dport" ] && [ -z "$_src" ] && [ -z "$_mac" ] || continue
				case "$_act" in
					block)  ip rule add pref 86 to "$_val" iif lo blackhole 2>/dev/null || true ;;
					vpn)    ip rule add pref 86 to "$_val" iif lo lookup 100 2>/dev/null || true ;;
					direct) ip rule add pref 86 to "$_val" iif lo lookup 200 2>/dev/null || true ;;
				esac
			done < "$SORTED_TSV"
		fi

		# Populate table 200 for active WAN device BEFORE arming iif lo prohibit/fwmark rules
		wan_dev_live=""
		for cand in $WAN_DEVS_CLEAN; do
			if ip link show dev "$cand" 2>/dev/null | grep -q 'UP'; then
				wan_dev_live="$cand"
				break
			fi
		done
		if [ -n "$wan_dev_live" ]; then
			if [ -n "$WAN_GW4" ] && valid_ipv4_cidr "$WAN_GW4"; then
				ip route replace default via "$WAN_GW4" dev "$wan_dev_live" table 200 2>/dev/null || \
					ip route replace default via "$WAN_GW4" dev "$wan_dev_live" onlink table 200 2>/dev/null || true
			else
				ip route replace default dev "$wan_dev_live" table 200 2>/dev/null || true
			fi
		else
			ip route flush table 200 2>/dev/null || true
		fi

		# Populate table 100 ONLY if wg interface is UP
		if ip link show dev "$WG_IF" 2>/dev/null | grep -q 'UP'; then
			ip route replace default dev "$WG_IF" table 100 2>/dev/null || true
			ip route flush cache 2>/dev/null || true
			if command -v wg >/dev/null 2>&1; then
				wg set "$WG_IF" fwmark 0x00200000 2>/dev/null || true
				# Reset stale kernel peer endpoint dst_cache / src4 on WAN IP or device changes
				wg show "$WG_IF" endpoints 2>/dev/null | while read -r _pk _ep; do
					[ -n "$_pk" ] && [ -n "$_ep" ] && [ "$_ep" != "(none)" ] && \
						wg set "$WG_IF" peer "$_pk" endpoint "$_ep" 2>/dev/null || true
				done
			fi
		else
			ip route flush table 100 2>/dev/null || true
		fi

		ensure_ip_rule 100 fwmark 0x00100000/0x00300000 lookup 100
		# Fail-closed stopgap: if WG is down (table 100 empty), prohibit immediately; never reach main!
		ensure_ip_rule 101 fwmark 0x00100000/0x00300000 prohibit
		ensure_ip_rule 110 fwmark 0x00200000/0x00300000 lookup 200
		ensure_ip_rule 111 fwmark 0x00200000/0x00300000 prohibit
		# Default router-local outbound traffic (iif lo) to VPN table 100, fail-closed prohibit before main!
		ensure_ip_rule 120 iif lo lookup 100
		ensure_ip_rule 121 iif lo prohibit
	else
		for p in 100 101 110 111 120 121; do
			while ip rule del pref "$p" 2>/dev/null; do :; done
		done
		ip route flush table 100 2>/dev/null || true
		ip route flush table 200 2>/dev/null || true
	fi
fi

# Manage WireGuard interface state gently on OpenWrt when switching to/from direct mode
if [ "$ACTION" = "apply" ] && [ -z "$ENV_FILE" ] && command -v ifup >/dev/null 2>&1; then
	if [ "$ENABLED" = "1" ] && [ "$MODE" = "direct" ]; then
		ifdown "$WG_IF" >/dev/null 2>&1 || true
	elif [ "$ENABLED" = "1" ] && [ "$MODE" != "direct" ]; then
		ifup "$WG_IF" >/dev/null 2>&1 || true
	fi
fi

if [ "$NO_DNSMASQ_RELOAD" = "0" ] && [ -x /etc/init.d/dnsmasq ]; then
	/etc/init.d/dnsmasq reload >/dev/null 2>&1 || /etc/init.d/dnsmasq restart >/dev/null 2>&1 || true
fi

clear_err
printf '%s\n' "$MODE" > "$RUN_DIR/active_mode"
exit 0
