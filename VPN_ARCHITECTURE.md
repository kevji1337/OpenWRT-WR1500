# WR1500 WireGuard-Only Architecture & Independent Fail-Closed Kill Switch

## 1. Architecture Overview (`wr1500-vpn` + `luci-app-wr1500-vpn`)

Built specifically for **Cudy WR1500 V1.0** (`1-core MIPS 24Kc 1000 MHz`, `128 MiB RAM`):
- **Single VPN transport:** **WireGuard only** (`kmod-wireguard`, `wireguard-tools`, `luci-proto-wireguard`). Zero Xray/VLESS/REALITY/Sing-box/Mihomo or multi-provider engines are installed or permitted.
- **Zero legacy `smartdns`/`pbr` duplication:** Replaced separate `smartdns` + `pbr` with a single deterministic engine [`package/network/config/wr1500-vpn/files/apply.sh`](package/network/config/wr1500-vpn/files/apply.sh) driving **`dnsmasq-full` (`nftset` + `conntrack`)**, **`nftables` (`table inet wr1500_vpn_ks` + `table ip wr1500_vpn_route4`)**, and **`iproute2` (`ip-full`)** policy tables (`table 100` = VPN, `table 200` = WAN).
- **Flow Offloading Forced OFF (`flow_offloading=0`, `flow_offloading_hw=0`):** Enforced by `99-wr1500-hardening` and `95-wr1500-vpn.uci-defaults` so neither `rtl8197f_nat.c` (`WR-03`) nor software flowtable shortcuts can bypass `nftables` Kill Switch inspection or per-packet policy marks.

---

## 2. Independent Fail-Closed Design

1. **Independence from OpenWrt `firewall4` (`fw4`):**
   - Policy classification (`mark_prerouting`, `mangle - 5`), NAT DNS interception (`dns_nat`, `dstnat - 5`), LAN-to-WAN forward guard (`forward_guard`, `filter - 10`), and router output guard (`output_guard`, `filter - 10`) live in **`table inet wr1500_vpn_ks`** — completely separate from `table inet fw4`.
   - Because `filter - 10` evaluates **before** `fw4`'s `filter` (`0`) chain, even `ct state established,related accept` inside `fw4` cannot re-allow an existing TCP stream over WAN once `wg0` goes down (`S17` verified `tcp_killed=True, leaks=0`), and deleting/restarting `fw4` (`S08`, `S09`) leaves the Kill Switch armed.
   - *Honest privilege boundary:* A local root/superuser administrator running `nft flush ruleset` or `nft delete table inet wr1500_vpn_ks` can manually dismantle any kernel netfilter table; `wr1500_vpn_ks` is independent of `fw4` restarts and service stops (`stop_service` preserves the active Kill Switch), not immune to root manual table deletion.

2. **Router-Local Traffic & Policy Routing (`table ip wr1500_vpn_route4` + `ip rule`):**
   - `table ip wr1500_vpn_route4` (`chain output_route`, `type route hook output priority mangle - 5`) uses IPv4 family so Linux `ip_route_me_harder()` reroutes socket-generated packets when fwmark changes.
   - Because some Linux kernels bind locally-originated sockets early before mark rerouting, [`apply.sh`](package/network/config/wr1500-vpn/files/apply.sh#L835-L895) pairs `output_route` with strict `ip rule` priorities:
     - `pref 80`: `to $LAN_NET4`, `${WAN_GW4}/32`, and `$WG_IF` connected subnet (`iif lo lookup main`) so local LAN management and kernel `fib_check_nh_v4_gw` nexthop validation for `via $WAN_GW4` never hit VPN/prohibit rules.
     - `pref 85`: `to $DIRECT_DNS iif lo lookup 200` (split-DNS direct lookups only in `split` mode).
     - `pref 86`: unconditional static `ipv4` rules (`iif lo lookup 100 / 200 / blackhole`).
     - `pref 90`: `fwmark 0x00300000/0x00300000 blackhole` (explicit `BLOCK`).
     - `pref 100` / `pref 101`: `fwmark 0x00100000/0x00300000 lookup 100` followed immediately by **`prohibit`** (`fail-closed` when `wg0` is down and `table 100` is empty — never reaches `main`!).
     - `pref 110` / `pref 111`: `fwmark 0x00200000/0x00300000 lookup 200` (WireGuard outer UDP + `DIRECT`) followed by `prohibit`.
     - `pref 120` / `pref 121`: `iif lo lookup 100` followed by `iif lo prohibit` (router-originated fallback protection).
   - Static rules (`90, 100, 101, 110, 111, 120, 121`) are kept atomic across reloads (`ensure_ip_rule`) instead of deleted and re-added on every rule edit.

3. **Dynamic WAN Interface & IP Roaming (`hotplug` + `apply`):**
   - [`30-wr1500-vpn.hotplug`](package/network/config/wr1500-vpn/files/30-wr1500-vpn.hotplug) triggers on `ifup`, `ifdown`, `ifupdate`, `iflink` and runs `apply.sh hotplug`.
   - `@wan_devs` tracks both `$WAN_IF` (from UCI/ubus `l3_device`, e.g., `pppoe-wan`, `eth0`) and explicit `WAN_DEVS` safely.
   - Because Linux WireGuard caches peer `dst_cache` / source `src4` across WAN IP reassignments (proven in netns `S12` failure diagnostics), `apply.sh` refreshes `wg set "$WG_IF" peer <pk> endpoint <ep>` on both `apply` and `hotplug` events so WireGuard immediately binds the new WAN IP/interface (`S10`, `S12` PASS).

4. **Boot Ordering & Fail-Safe Validation:**
   - [`wr1500-vpn.init`](package/network/config/wr1500-vpn/files/wr1500-vpn.init) starts at **`START=18`** — *before* `dnsmasq` (`19`) and `network` (`20`) — preventing cold-boot WAN races (`S13` PASS).
   - Every candidate ruleset is syntax-checked via `nft -c -f` *before* touching the live kernel or overwriting `/var/run/wr1500-vpn`; invalid rules exit non-zero leaving the prior good Kill Switch intact (`S22`, `S23` PASS).
   - Unsafe broad `DIRECT` exclusions (`192.168.0.0/16`, `10.0.0.0/8`, `172.16.0.0/12`, `100.64.0.0/10`, `26.0.0.0/8`, `0.0.0.0/0`, `< /8` IPv4, `::/0` / `fc00::/7` / `fe80::/10` IPv6) are rejected. Local LAN ranges are excluded from WAN routing and handled prior to WAN egress rules.

---

## 3. Split-DNS, Domain Rules, IPv6, and Shared CDN Constraints

- **Unified classification sets:** `dnsmasq-full` populates BOTH `4#inet#wr1500_vpn_ks#dns_r_<idx>_v4` and `4#ip#wr1500_vpn_route4#dns_r_<idx>_v4` atomically per domain response with configurable `DNS_TIMEOUT` (default `4h`) and bounded capacity (`MAX_DNS_ENTRIES=4096`).
- **Rule priority & shared CDN handling:** `mark_prerouting`, `wan_egress_guard`, `wan_router_guard`, and `output_route` iterate rules in exact sorted `priority` order (`1..65535`). In `wan_egress_guard` / `wan_router_guard`, **`vpn` actions execute `drop` BEFORE lower-priority `direct` `return` rules**. Therefore, if `secret-cdn.org` (`vpn`, priority `20`) and `shared-cdn.by` (`direct`, priority `30`) resolve to the same CDN IP, that IP is conservatively forced onto VPN / blocked on WAN (`S16` PASS).
- **IDN / Punycode:** [`punycode.awk`](package/network/config/wr1500-vpn/files/punycode.awk) converts Unicode labels (such as `.бел` -> `xn--90ais`, `.рф` -> `xn--p1ai`) into valid ASCII ACE labels for `dnsmasq-full` without external Python/libidn bloat on flash.
- **DNS/DoT/DoQ/DoH/IPv6 protections:**
  - `dns_nat` redirects all LAN TCP/UDP `:53` queries to router `dnsmasq-full`.
  - `forward_guard` drops TCP/UDP `:853` (DoT/DoQ bypass).
  - `wan_egress_guard` / `wan_router_guard` drops IPv6 WAN egress when `block_ipv6_wan='1'` (`S20` PASS).
  - **Honest DoH / CDN Caveat:** DoH operates over TCP/443 HTTPS, which cannot be universally distinguished from ordinary HTTPS purely by L4 port filtering without MITM TLS inspection. When `block_known_doh='1'`, `wr1500-vpn` blocks known DoH domains (`local=/dns.google/` etc.) and known public DoH resolver IPs on non-`wg0` interfaces. Domain-based routing via IP `nftset` also cannot distinguish two unrelated sites sharing one CDN IP at the exact same moment except by conservative priority ordering (`VPN`/`BLOCK` wins over `DIRECT`).

---

## 4. Centralized 3-Mode Control in LuCI (`luci-app-wr1500-vpn`)

Implemented with standard OpenWrt JS `view` + `ubus` (`ucode` backend [`wr1500_vpn.uc`](package/network/config/wr1500-vpn/files/wr1500_vpn.uc)):
1. **Split Tunneling (`mode='split'`):** Enforces prioritized `DIRECT`/`VPN`/`BLOCK` rules (`domain`, `domain_suffix`, `tld`, `ipv4`, `ipv6`, `src_ip`, `src_mac`, `dport`, `proto`, `device`), split-DNS, and fail-closed default VPN routing.
2. **Full VPN (`mode='full'`):** Ignores `DIRECT` exceptions and routes all non-local internet traffic strictly through `wg0` (`0` WAN egress allowed except WG endpoints/DHCP).
3. **Direct / VPN Off (`mode='direct'`):** Intentionally disables WireGuard (`ifdown wg0` on router) and WAN Kill Switch after an explicit UI confirmation modal while **preserving all saved WG keys/rules** and keeping explicit `BLOCK` rules and standard `fw4` firewall enforced (`M02` PASS).

- **Failure vs Manual Off Distinction:** Status panel distinguishes `connected` (green), `tunnel_down_blocked` (red), `handshake_stale_blocked` (deep orange), and `manual_off` (amber), with 5-second live polling of `wg0` handshake age, RX/TX byte counters (never reading or returning WireGuard private/preshared keys), active WAN device, Kill Switch status, rule conflicts, and last error.
- **LAN / LuCI Preservation:** `S25` and `M01`–`M04` confirm `192.168.1.0/24` LAN and LuCI management remain reachable in every mode and across all mode transitions.
- **Unsupported Feature Scope:** Client Windows process-name matching (`PROCESS-NAME`) is intentionally omitted as architecturally unfeasible on the router without host endpoint agents.
