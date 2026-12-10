# Automated Network, WireGuard Kill Switch & Leak Test Report

- **CI Run:** [`48572943216`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48572943216) (commit `7420e785b8`)
- **Job:** `Linux Netns WireGuard Kill Switch & Leak Suite` (**2m 16s**, **PASSED**)
- **Raw Machine Report:** `wr1500-netns-test-report/netns_test_results.json` (**29 / 29 PASSED**, **0 FAILED**)
- **Test Harness:** [`tests/netns/run_vpn_tests.py`](tests/netns/run_vpn_tests.py) (4 isolated Linux network namespaces: `ns_lan`, `ns_router`, `ns_wan`, `ns_vps`; real kernel WireGuard interfaces; real `dnsmasq-full` with `--nftset`; real HTTP/UDP/DNS endpoints; real `tcpdump` packet capture on `wan_isp` for zero-leak verification).
- **Command to Reproduce (Linux host with `root`, `nftables`, `wireguard-tools`, `dnsmasq`, `tcpdump`, `iproute2`, `curl`):**
  ```sh
  sudo python3 -B tests/netns/run_vpn_tests.py --report-json reports/netns_test_results.json
  ```

---

## 1. Scenario Results (`S01`–`S25` + `M01`–`M04`)

| ID | Scenario | Expected | Actual | Result | Packet Capture / Proof |
|---|---|---|---|---|---|
| `S01` | Normal WireGuard operation | VPN via `vps`, DIRECT via `wan`, router output via `vps`/`wan` | `client_vpn=OK:vps:203.0.113.80 client_dir=OK:wan:198.51.100.80 router_vpn=OK:vps:203.0.113.80` | **PASS** | Verified normal split traffic |
| `S02` | WireGuard server unreachable | `0` packets to `203.0.113.80` on WAN; DIRECT OK | `vpn_blocked=True router_blocked=True direct=OK:wan:198.51.100.80 leaks=0` | **PASS** | `0` leaks on `wan_isp` pcap |
| `S03` | UDP packet loss on WG transport | No plaintext fallback to WAN | `vpn_blocked=True leaks=0` | **PASS** | `0` leaks |
| `S04` | Stale WireGuard handshake | `0` plaintext packets on WAN | `vpn_blocked=True leaks=0` | **PASS** | `0` leaks |
| `S05` | `wg0` interface disabled | Blocked fail-closed; DIRECT works | `vpn_blocked=True direct=OK:wan:198.51.100.80 leaks=0` | **PASS** | `0` leaks |
| `S06` | Policy daemon stopped | KS persists untouched; `0` WAN leaks | `ks_armed=True leaks=0` | **PASS** | `0` leaks |
| `S07` | Policy engine restarted | `0` packet leaks across atomic reloads | `reloaded=True (OK:vps:203.0.113.80) leaks=0` | **PASS** | `0` leaks (with `ensure_ip_rule` keeping static rules atomic) |
| `S08` | Firewall stopped (`fw4` deleted) | Independent `table inet wr1500_vpn_ks` prevents leak | `ks_independent=True leaks=0` | **PASS** | `0` leaks |
| `S09` | Firewall restarted | `filter -10` enforces KS ahead of `fw4` | `vpn_blocked=True leaks=0` | **PASS** | `0` leaks |
| `S10` | WAN interface changed dynamically | Adapts `@wan_devs` with `0` leaks | `direct=True vpn=True leaks=0` | **PASS** | `0` leaks (`wan0` -> `wan_alt` -> `wan0`) |
| `S11` | PPPoE / WAN reconnect simulation | `0` leaks across link flap | `vpn_blocked=True leaks=0` | **PASS** | `0` leaks |
| `S12` | WAN IP change | WG roams to new WAN IP; `0` leaks | `vpn_after_ip_change=True (OK:vps:203.0.113.80) leaks=0` | **PASS** | `0` leaks (hotplug `endpoint` `dst_cache` refresh) |
| `S13` | Cold boot (KS armed before WAN up) | `0` boot-race packets | `cold_boot_blocked=True leaks=0` | **PASS** | `0` leaks |
| `S14` | DNS restart & IDN Punycode (`.бел`) | Split-DNS + `nftset` survive restart cleanly | `by=198.51.100.80 bel=198.51.100.81 post_restart=198.51.100.80` | **PASS** | Verified `xn--90ais` & `dnsmasq` restart |
| `S15` | DNS cache / `nftset` timeout expiration | Expired IP fails closed cleanly | `before_exp=True after_exp_blocked=True leaks=0` | **PASS** | `0` leaks (`2s` timeout verified) |
| `S16` | Shared CDN IP conservative override | VPN rule overrides DIRECT cleanly | `routed=OK:vps:198.51.100.50 leaks=0` | **PASS** | `0` WAN leaks for shared CDN IP |
| `S17` | Established TCP mid-stream `wg0` drop | Existing `conntrack` TCP cannot leak via WAN | `tcp_killed=True leaks=0` | **PASS** | `0` WAN leaks |
| `S18` | UDP traffic policy & leak isolation | DIRECT UDP passes; VPN UDP blocked when down | `direct_udp_ok=True leaks=0` | **PASS** | `0` leaks |
| `S19` | QUIC (UDP/443) traffic handling | QUIC goes via `wg0`; blocked when `wg0` down | `quic_vpn=True leaks=0` | **PASS** | `0` leaks |
| `S20` | IPv6 WAN leak prevention | `0` IPv6 packets egress WAN | `ipv6_blocked=True leaks=0` | **PASS** | `0` IPv6 WAN packets |
| `S21` | DNS `:53` intercept, DoT `:853` & DoH block | All `:53` intercepted; `:853` & DoH dropped | `intercepted=198.51.100.80 dot_blk=True doh_blk=True leaks=0` | **PASS** | `0` bypass packets |
| `S22` | Invalid user configuration rejection | Unsafe RFC1918/`26.0.0.0/8`/`0.0.0.0/0`/bad domain rejected | `Rejected all 5 invalid rules` | **PASS** | `Rule 'b5': invalid priority '99999'` |
| `S23` | KS integrity after rule validation failure | Previous good KS stays active | `ks_preserved=True leaks=0` | **PASS** | `0` leaks |
| `S24` | DIRECT traffic works with WG UP and DOWN | `198.51.100.80` reachable on WAN | `OK:wan:198.51.100.80` | **PASS** | Verified HTTP 200 `OK:wan` |
| `S25` | LAN & LuCI access preserved | `192.168.1.1:8080` reachable from LAN | `OK:router_luci:192.168.1.1:8080` | **PASS** | Verified HTTP 200 `OK:router_luci` |
| `M01` | Mode transition `Split` -> `Full VPN` | No DIRECT exceptions on WAN; LAN works | `full_blocks_direct=True lan=True leaks=0` | **PASS** | `0` WAN leaks in Full VPN mode |
| `M02` | Mode transition `Full` -> `Direct (VPN Off)` | WAN works; BLOCK rules stay enforced; LAN works | `wan=OK:wan:198.51.100.80 block_enforced=True lan=True blk_leaks=0` | **PASS** | `0` BLOCK leaks in Direct mode |
| `M03` | Mode transition `Direct` -> `Split` re-arm | Kill Switch immediately blocks WAN again | `split_rearmed=True direct=OK:wan:198.51.100.80 leaks=0` | **PASS** | `0` leaks after re-arming Split mode |
| `M04` | Selector rule (`src_mac` + `tcp` + `dport 80`) priority override | Device rule forces host to VPN even over DIRECT IP rule | `mac_vpn_override_blocked_wan=True leaks=0` | **PASS** | `0` leaks for MAC+port override |

---

## 2. Engineering Findings Uncovered & Fixed via Netns Testing

1. **Linux `table inet` `route` hook vs `ip_route_me_harder` (`S01`):** Placing `type route hook output` inside `table inet` failed to trigger IPv4 reroute for router-local sockets on kernel 7.0; moving `output_route` to IPv4 `table ip wr1500_vpn_route4` + pairing `pref 80/85/86/120/121` `ip rule`s fixed router-local VPN/DIRECT routing cleanly.
2. **Router-local `WAN_GW4` `/32` preservation (`S01`, `S07`, `S10`):** When `pref 120 iif lo lookup 100` / `pref 121 iif lo prohibit` existed without `${WAN_GW4}/32` in `pref 80`, kernel `fib_check_nh_v4_gw` hit `prohibit`/`table 100`, causing `ip route replace default via $WAN_GW4 table 200` to fail (`Nexthop has invalid gateway`) and fall back to a broken gateway-less `default dev wan0`. Preserving `${WAN_GW4}/32` in `pref 80` and using `onlink` fallback (never dropping `via $WAN_GW4`) fixed both.
3. **WireGuard `peer->endpoint_cache` stale `src4`/`dst_cache` across WAN IP/device changes (`S12`, `S10`):** Flushing routing cache alone was insufficient; executing `wg set "$WG_IF" peer <pk> endpoint <ep>` on both `apply` and `hotplug` immediately resets kernel peer `dst_cache` and enables instant WireGuard roaming.
4. **Atomic static `ip rule` preservation (`S07`):** Retaining static kill-switch rules (`90, 100, 101, 110, 111, 120, 121`) via `ensure_ip_rule()` eliminates transient rule-table gaps during live config reloads.
5. **Non-atomic `dnsmasq` restart & WireGuard 5s `REKEY_TIMEOUT` harness artifact (`S15`, `S07`):** Fixed orphan `dnsmasq` cleanup (`pkill -x dnsmasq` + `exec dnsmasq -k`) and added post-fault `wait_wg_ready()` polling in negative link-down test teardowns so WireGuard's kernel 5-second handshake rate-limit does not bleed across independent scenarios.

---

## 3. Verification Boundaries (Automated Test vs Physical Silicon)
- **Automated Test Verified:** Policy routing, independent `nftables` Kill Switch, `conntrack` mid-stream cut-off, DNS `:53` hijack, DoT `:853` drop, known DoH blocking, Punycode IDN `.бел`, `nftset` expiration, WAN IP/device roaming, invalid config rejection, and all 3 mode transitions in Linux network namespaces on x86_64 runner kernel `7.0.0`.
- **Hardware Validation Required:** Identical behavior on target Linux `6.18.52` MIPS `24Kc` kernel inside WR1500 (`pppoe-wan` real LCP/IPCP lifecycle, OpenWrt `procd` `ujail` `dnsmasq` permissions for `--nftset`, RTL8367RB DSA switch ports, and LuCI frontend click-through over HTTPS).
