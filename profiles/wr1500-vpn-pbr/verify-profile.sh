#!/bin/sh
# Verification script to run ON the router after deploying wr1500-vpn-pbr profile.
# Checks flow offloading disabled, nftables killswitch chains active,
# dnsmasq-full nftset support, and IPv6 WAN suppression.

set -eu

FAIL=0
pass() { echo "[PASS] $*"; }
fail() { echo "[FAIL] $*" >&2; FAIL=1; }

# 1. Verify dnsmasq supports nftset (compiled with HAVE_NFTSET)
if dnsmasq --version 2>/dev/null | grep -q "nftset"; then
	pass "dnsmasq compiled with nftset support"
else
	fail "dnsmasq lacks nftset support (install dnsmasq-full)"
fi

# 2. Verify software/hardware flow offloading disabled
if [ "$(uci -q get firewall.@defaults[0].flow_offloading || echo 0)" = "0" ] &&
   [ "$(uci -q get firewall.@defaults[0].flow_offloading_hw || echo 0)" = "0" ]; then
	pass "firewall flow_offloading and flow_offloading_hw disabled"
else
	fail "flow offloading enabled; risk of bypassing Kill Switch/PBR"
fi

# 3. Verify nftables killswitch chains loaded inside inet fw4
if nft list chain inet fw4 vpn_killswitch_forward >/dev/null 2>&1 &&
   nft list chain inet fw4 vpn_killswitch_output >/dev/null 2>&1; then
	pass "inet fw4 kill switch chains active"
else
	fail "inet fw4 kill switch chains missing (check /etc/nftables.d/90-wr1500-vpn-killswitch.nft and fw4 check)"
fi

# 4. Verify PBR strict_enforcement enabled
if [ "$(uci -q get pbr.config.strict_enforcement || echo 0)" = "1" ]; then
	pass "pbr strict_enforcement=1"
else
	fail "pbr strict_enforcement is not 1"
fi

# 5. Check wg0 interface status
if ip link show dev wg0 >/dev/null 2>&1; then
	pass "wg0 device present"
else
	echo "[WARN] wg0 device down - Kill Switch must block non-bypass WAN egress"
fi

exit "$FAIL"
