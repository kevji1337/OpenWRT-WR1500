# Performance & Resource Budget Report — Cudy WR1500 V1.0 (`1-Core MIPS 24Kc 1000 MHz`, `128 MiB RAM`, `16 MiB Flash`)

> [!IMPORTANT]
> **Throughput, WireGuard Mbps, CPU load, idle RAM, and SoC temperature under load were NOT measured on physical silicon during this audit** and remain marked **Hardware Validation Required**. All values below describe verified architectural choices, image/flash sizes, and resource bounds from the firmware config and build outputs.

---

## 1. Platform Constraints & Priority Hierarchy

1. **Security** (fail-closed Kill Switch, stack/PIE/RELRO mitigations, `flow_offloading=0`)
2. **Stability** (stock `1000 MHz` clock, voluntary kernel preemption + `softlockup_panic` + `ramoops` + `rtl819x_wdt`, bounded `nftset` memory)
3. **Performance** (single unified split-DNS/PBR pipeline, MSS clamping, removed duplicate DNS/VPN daemons)
4. **Extra Features** (minimal standard LuCI `wr1500_vpn` view without bloat)

---

## 2. Eliminated Resource Bloat (RAM, Flash & Background CPU)

Replaced heavyweight or overlapping components with a lean built-in stack:
- **Removed `smartdns` + `pbr` + extra LuCI `proton2025` theme assets:** Avoids running two competing DNS daemons (`smartdns` + `dnsmasq`) and heavy shell/nft scripts on 128 MiB RAM.
- **Single DNS Resolver (`dnsmasq-full` with `-DHAVE_NFTSET` & `-DHAVE_CONNTRACK`):** Populates dual `nftables` IPv4 sets directly in C on DNS resolution, avoiding polling scripts.
- **Single VPN Kernel Path (WireGuard only):** No Xray-core/Sing-box/Mihomo Go runtime (~15–30 MiB RSS + heavy GC pauses on single-core MIPS) is included.
- **No DPI/IDS/IPS:** Suricata/Snort/netifyd excluded to preserve packet-forwarding headroom.

---

## 3. Bounded Runtime Memory & SPI-NOR Wear Protections

- **Dynamic `nftset` Memory Cap:** Each dynamic domain/TLD set (`dns_r_<idx>_v4`) in [`apply.sh`](package/network/config/wr1500-vpn/files/apply.sh) is explicitly bounded with `timeout 4h` (configurable `dns_set_timeout`) and **`size 4096`** (`max_dns_entries`) so malicious/heavy DNS bursts cannot exhaust 128 MiB DDR2 via unbounded netfilter set growth.
- **RAM-Backed Ephemeral State (Zero Flash Wear During Normal Operation):** `ruleset.nft`, `dnsmasq_vpn.conf` (`/tmp/dnsmasq.d`), `/var/run/wr1500-vpn/*` (`active_mode`, `conflicts.txt`, `last_error`), and `dnsmasq` lease/cache state operate in `tmpfs` RAM (`/tmp` / `/var/run`), writing to SPI-NOR `/overlay` **only** when the user explicitly commits UCI changes via LuCI/CLI.
- **Kernel Diagnostics Trade-off (`CONFIG_KERNEL_KALLSYMS=y`):** Adds compressed symbol table to kernel (`vmlinux`), costing ~250–350 KiB of Flash/RAM. Given ~6+ MiB free writable flash headroom and the high value of readable panic backtraces in `ramoops@7000000` during hardware burn-in, keeping `KALLSYMS=y` is justified.

---

## 4. Networking & Tunnel Efficiency Analysis

- **PPPoE + WireGuard Path MTU & MSS Clamping:** Over PPPoE (`1492` B L3 MTU) + WireGuard IPv4 encapsulation (`60–80` B overhead), default `wg0` MTU (`1412` B) prevents outer UDP fragmentation. [`apply.sh`](package/network/config/wr1500-vpn/files/apply.sh#L589-L591) applies `tcp flags syn / syn,rst tcp option maxseg size set rt mtu` bidirectionally on `wg0` in `forward_guard` to prevent Path MTU blackholes.
- **Why Flow Offloading Remains Off (`flow_offloading=0`, `flow_offloading_hw=0`):**
  - Enabling `flow_offloading_hw` on RTL8197F triggers `WR-03` (`rtl8197f_nat.c` NAPT ASIC offload bypassing `nftables` filters) and violates Security Priority #1.
  - Pure `iptables`/`nftables` software flowtable offload can also bypass per-packet mark re-evaluation when DNS sets expire or policy modes switch.
  - **Expected hardware trade-off (requires measurement):** Without hardware NAPT offload, WireGuard ChaCha20-Poly1305 crypto + PPPoE + software forwarding runs completely on the **single-core MIPS 24Kc @ 1000 MHz** (no AES-NI / NEON / SIMD). Expect WireGuard VPN throughput to be **substantially below 500 Mbps**, whereas `DIRECT` WAN flows avoid ChaCha20-Poly1305 encryption overhead. Exact Mbps, latency under load (bufferbloat with vs without `kmod-sched-cake` SQM), and `softirq` saturation must be measured on hardware per [`HARDWARE_VALIDATION.md`](HARDWARE_VALIDATION.md).
- **Thermal & Clock Conservative Policy (`1000 MHz`):** Overclock (`1200 MHz`) stays **disabled** (`cpuclk.main.clock='1000'`) to preserve PLL/DDR2 timing margins and prevent thermal instability under 24/7 sustained WireGuard load (RTL8197FH lacks hardware thermal-sensor auto-throttling verification in this codebase).
