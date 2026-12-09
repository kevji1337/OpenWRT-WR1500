# Security Hardening & Network Profile Architecture

## 1. Compiler, Kernel & Userspace Mitigations (`configs/cudy_wr1500_hardened.config`)

All controls below were verified in `ci-reports/resolved.config` of green CI build `48257088832` (`94ce869aa1`):

- **Kernel stack smashing protection:** `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y` (`CONFIG_KERNEL_STACKPROTECTOR_STRONG=y`).
- **Diagnostic symbol resolution:** `CONFIG_KERNEL_KALLSYMS=y` (populates `ramoops` crash backtraces on `0x7000000`).
- **Kernel lockup / stall resilience:** `CONFIG_KERNEL_PREEMPT_VOLUNTARY=y`, `CONFIG_KERNEL_SOFTLOCKUP_DETECTOR=y`, `CONFIG_KERNEL_BOOTPARAM_SOFTLOCKUP_PANIC=y`, `CONFIG_KERNEL_DETECT_HUNG_TASK=y` (pairs with `rtl819x_wdt` to reboot instead of wedging silently).
- **Userspace binary hardening:** `CONFIG_PKG_CC_STACKPROTECTOR_STRONG=y`, `CONFIG_PKG_FORTIFY_SOURCE_2=y`, `CONFIG_PKG_RELRO_FULL=y`.
- **Signed package verification:** `CONFIG_SIGNED_PACKAGES=y`, `CONFIG_SIGNATURE_CHECK=y`; `custom-feed`, `luci-theme-proton2025`, and third-party `packages.tdrk.dev` binary references are removed.
- **`libubox` `jshn -r` hardening (`835f17d5cb`):** Restricted key pass-through to `[A-Za-z0-9_.:-]`, replacing any other characters with `_`.
- **`rt-loader` & `spic` hardening:** Fixed `memcpy()` non-void missing `return` (`e8d7a3c121`), MIPS cache barrier `sync; ehb`, zero-count guard, and `SPIC_MAX_TX_NOADDR_DATA` bounds (`3` B).

---

## 2. First-Boot Defaults (`board.d/04_defaults`, `uci-defaults/99-wr1500-hardening`)

Designed so initial provisioning occurs over trusted **wired LAN Ethernet (`192.168.1.1`)** without exposing an unpassworded root session over Wi-Fi or WAN:

1. **Wi-Fi starts disabled:** Removed `ucidef_set_wireless` auto-enable blocks from `target/linux/realtek/rtl8197f/base-files/etc/board.d/04_defaults` (retaining `ucidef_set_country`). Standard `mac80211.uc` leaves radios `disabled='1'` until the operator configures credentials and enables wireless.
2. **No baked static root password:** Preserves OpenWrt's standard passwordless-until-first-set local Ethernet provisioning without embedding a shared secret across firmware images; local password reset remains accessible via failsafe Ethernet.
3. **Administrative interface isolation (`99-wr1500-hardening`):**
   - `firewall.@zone[wan]`: `input='REJECT'`, `output='ACCEPT'`, `forward='REJECT'`; `synflood_protect='1'`.
   - `dropbear.@dropbear[0].Interface='lan'` (defense-in-depth binding SSH daemon strictly to LAN).
   - `uhttpd.main.redirect_https='1'` (`luci-ssl` + `px5g-mbedtls`).
4. **Firewall/PBR offloading guard:** Forces `flow_offloading='0'` and `flow_offloading_hw='0'` by default to prevent `WR-03` (`rtl8197f_nat.c`) hardware NAPT / ARP-route bypass of `nftables`.
5. **Conservative CPU clock:** Sets `cpuclk.main.clock='1000'` (no overclock by default).
6. **Zero telemetry:** Removed `luci-theme-proton2025` (no external GitHub release checks); no phone-home daemons added.

---

## 3. Hardened TFTP Recovery Kit (`tools/wr1500-installer/`)

Addresses `WR-16` with verified cross-platform tooling (`recovery_install.py`, `tftp.sh`, `tftp.bat`, `test_recovery_install.py`):

- Enforces **SHA-256 checksum** matching against `sha256sums` before reading network interfaces.
- Enforces **Cudy WR1500 header & partition checks:** `OEM_BOOT` magic at `0x1FC00`, Realtek `cs6c` / `uImage` header at payload (`0x30000`), SquashFS `hsqs` rootfs signature, `fwtool` metadata containing `cudy,wr1500` / `R76` (unless `--stock-recovery`, which still requires `OEM_BOOT`), and strict `<= 16,384,000` B payload check after `0x30000`.
- Checks initial TFTP ACK source IP matches target `192.168.1.6`, validates local `/24` route, and drains duplicate ACKs cleanly (RFC 1123 Sorcerer's Apprentice fix).
- **Important bootloader caveat:** Completion of TFTP block transfer only means the bootloader received the image into RAM; flashing to SPI-NOR proceeds asynchronously inside U-Boot (`>= 2–3` minutes) — power must NOT be disconnected until reboot completes.

---

## 4. Isolated Fail-Closed PPPoE + WireGuard + PBR Profile (`profiles/wr1500-vpn-pbr/`)

Sanitized optional deployment profile separated from base image (zero secrets, IPs, or credentials committed):

- **WAN (PPPoE):** `peerdns='0'`, `ipv6='0'` (`pppoe-wan`).
- **WireGuard (`wg0`):** `route_allowed_ips='0'`, `persistent_keepalive='25'`, static IPv4 endpoint recommended for fast PPPoE reconnect recovery.
- **Domain & IP Split Tunneling:** Built firmware includes **`dnsmasq-full 2.93-r3` with `-DHAVE_NFTSET` and `conntrack`**. `pbr` (`strict_enforcement='1'`) populates `nftset` for whitelisted `.by` / `.ru` domains/subdomains and IPv4 subnets via WAN, routing all other traffic through `wg0` (`vpn_zone`).
- **Independent `nftables` Kill Switch (`90-wr1500-vpn-killswitch.nft`):** Hooks `forward` & `output` at **`priority filter - 5`** (evaluated **before** fw4's `ct state established,related accept`):
  - Drops all IPv6 forwarding/output to WAN (`meta nfproto ipv6 oifname @wan_devs`) unless explicitly inside `wg0` (`CVE-2026-139281` IPv6 reassembly bypass + Happy Eyeballs leak mitigation).
  - Blocks non-exempt LAN->WAN forwarding (`oifname @wan_devs`) unconditionally, allowing direct WAN egress **only** for `wg0_endpoint` UDP + `@by_ru_bypass4` / `@pbr_wan_4` sets.
  - Blocks router UDP `53` / TCP `53,853` leaks over raw WAN; forces LAN port `53` DNS onto router (`DNAT` / `redirect`).
  - Verified syntax cleanly in CI `48257088832` (`sudo nft -c -f`).
- **Disclosed Limitations (Static / Architectural):**
  - **Shared CDN / Reverse-Proxy IPs:** If an allowed `.by`/`.ru` domain shares a CDN IP with non-exempt sites, `nftset` IP entries will also allow that CDN IP directly during the set timeout window.
  - **Client DoH / DoT:** Encrypted client DNS (DoH `443`, Android Private DNS `853`) bypasses router DNS snooping; `853` is rejected, forcing DNS back through router `53` or keeping unknown flows safely inside WireGuard.
  - **Performance expectation (unmeasured):** Single-core 1000 MHz MIPS 24Kc without SIMD/AES-NI software-encrypts ChaCha20-Poly1305 WireGuard; 500 Mbps WAN line rate over VPN will likely CPU-saturate well below wire speed (direct WAN PPPoE bypasses WireGuard crypto). Must be measured via `iperf3` on hardware.
