# Security Hardening & Threat Boundary Verification — Phase 3

## 1. Compiler, Kernel & Binary Hardening (`resolved.config` + Build Logs)

Verified both in `configs/cudy_wr1500_hardened.config` -> `ci-reports/resolved.config` AND directly in compiler/linker command invocations in `logs/package/network/services/dnsmasq/full/compile.txt` and `dropbear/compile.txt`:

| Control | Config Symbol | Observed Compiler/Linker Evidence |
|---|---|---|
| Kernel Stack Protector Strong | `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y` | Enforced in kernel `resolved.config` |
| Userspace Stack Protector Strong | `CONFIG_PKG_CC_STACKPROTECTOR_STRONG=y` | `-fstack-protector-strong` |
| Fortify Source Level 2 | `CONFIG_PKG_FORTIFY_SOURCE_2=y` | `-D_FORTIFY_SOURCE=2 -I.../include/fortify` |
| Full RELRO (Immediate Binding) | `CONFIG_PKG_RELRO_FULL=y` | `-Wl,-z,now -Wl,-z,relro` / `-znow -zrelro` |
| Position-Independent Executables (ASLR) | `CONFIG_PKG_ASLR_PIE_REGULAR=y` | `-DPIC -fpic` + `-specs=.../include/hardened-ld-pie.specs` |
| Format String Hardening | OpenWrt default + hardened flags | `-Wformat -Werror=format-security` |
| Kernel Diagnostics (`ramoops`) | `CONFIG_KERNEL_KALLSYMS=y`, `CONFIG_KERNEL_PREEMPT_VOLUNTARY=y`, `CONFIG_KERNEL_SOFTLOCKUP_DETECTOR=y`, `CONFIG_KERNEL_BOOTPARAM_SOFTLOCKUP_PANIC=y`, `CONFIG_KERNEL_DETECT_HUNG_TASK=y` | Crash traces preserved across watchdog reboot in `ramoops@7000000` (`0x28000` B) |
| Signed APK Packages & CycloneDX BOM | `CONFIG_SIGNED_PACKAGES=y`, `CONFIG_SIGNATURE_CHECK=y`, `CONFIG_JSON_CYCLONEDX_SBOM=y` | `packages.adb` + signed APK index + native `.bom.cdx.json` |

---

## 2. Supply Chain & APK Feed Isolation

- **Fixed `CONFIG_IMAGEOPT` + `CONFIG_VERSIONOPT`:** Resolved the Phase 2 regression where missing `CONFIG_IMAGEOPT=y` dropped `VERSIONOPT`. Verified `CONFIG_VERSION_REPO="file:///etc/apk/local-repo"` in `resolved.config`.
- **Zero Untrusted Custom Repos:** Removed `packages.tdrk.dev`, `custom-feed`, and `luci-theme-proton2025` (no external GitHub API polling or unverified third-party binaries).
- **Pinned OpenWrt Feeds (`feeds.conf.default`):** All 5 upstream feeds (`packages`, `luci`, `routing`, `telephony`, `video`) pinned to exact immutable commit SHAs.
- **First-Boot Remote Feed Neutralization:** [`99-wr1500-hardening`](target/linux/realtek/rtl8197f/base-files/etc/uci-defaults/99-wr1500-hardening) comments out `http(s)://` URLs in `/etc/apk/repositories.d/distfeeds.list` so incompatible upstream snapshot packages (different `vermagic`/ABI/signing key) cannot be pulled accidentally.
- **Signing Key Strategy:** CI workflow supports persistent keys via repository secrets (`WR1500_APK_SIGNING_KEY_PEM` / `WR1500_APK_VERIFY_KEY_PEM`) with automatic fallback to `ephemeral_per_build` when secrets are unconfigured. Private keys are never committed or published.

---

## 3. First-Boot Access Control & Network Trust Boundaries

| Boundary | Policy Implemented (`04_defaults`, `99-wr1500-hardening`, `95-wr1500-vpn.uci-defaults`) |
|---|---|
| **WAN -> Router** | `firewall.@zone[wan]` `input=REJECT`, `forward=REJECT`, `synflood_protect=1`. Neither SSH (`dropbear`), LuCI (`uhttpd`), nor RPC is exposed on WAN. |
| **SSH (`dropbear`)** | Explicitly bound to `lan` only (`dropbear.@dropbear[0].Interface='lan'`). |
| **LuCI / `uhttpd`** | Standard upstream OpenWrt LuCI (`luci-ssl` HTTPS redirect `redirect_https=1`) with official `luci-theme-openwrt-2020` / `bootstrap`. |
| **Wi-Fi Radios** | Disabled by default on first boot (`ucidef_set_wireless` auto-enable removed in `04_defaults`); no unauthenticated/open AP exposes passwordless setup. |
| **Root Password** | **No static baked root password** embedded across images. Initial provisioning requires physical Ethernet connection to LAN (`192.168.1.1`) or OpenWrt failsafe reset. |
| **CPU Overclock** | Stock `1000 MHz` enforced on boot (`cpuclk.main.clock='1000'`); experimental `1200 MHz` disabled. |
| **Hardware Offloading** | `flow_offloading=0`, `flow_offloading_hw=0` enforced in both `99-wr1500-hardening` and `95-wr1500-vpn.uci-defaults` to eliminate `WR-03` NAPT firewall/PBR bypass. |

---

## 4. LuCI & RPC Input / Secret Protection (`wr1500-vpn`)

- **Least-Privilege `rpcd` ACL ([`luci-app-wr1500-vpn.json`](package/utils/luci-app-wr1500-vpn/root/usr/share/rpcd/acl.d/luci-app-wr1500-vpn.json)):** Read (`status`, `validate`, `export_config`) and write (`set_mode`, `apply`, `import_config`) scoped strictly to `wr1500.vpn` + `wr1500_vpn` UCI.
- **Zero Secret Leakage in Status / Exports / Logs:** [`wr1500_vpn.uc`](package/network/config/wr1500-vpn/files/wr1500_vpn.uc) parses `wg show <iface> dump` columns strictly skipping private/preshared key columns, never calls `/etc/config/network` key fields in `export_config`, and logs only operational mode/error messages.
- **Injection & Misconfiguration Defense:** [`apply.sh`](package/network/config/wr1500-vpn/files/apply.sh) rejects malformed shell/nft metacharacters, unsafe `DIRECT` CIDRs (`0.0.0.0/0`, RFC1918, `100.64.0.0/10`, `26.0.0.0/8`, `< /8`), non-UCI interface names, invalid ports/MACs, and validates `nft -c -f` before atomic kernel apply (`S22`, `S23`).
- **`libubox` `jshn -r` Key Sanitization:** Preserves Phase 1/2 hardening (`835f17d5cb`) restricting `jshn` key emission to `[A-Za-z0-9_.:-]`.
- **Kernel & Driver Memory / Bus Fixes Preserved:** Includes Phase 1/2 fixes for `rtw89` (`105` radar lock, `128` RX tag retry bounds, `124` console throttle, `123` queue teardown, `132` PS buffer atomic lock/accounting), `rtl8197f_eth.c` ring bounds, `spi-realtek-spic.c` TX bounds, and `rt-loader` cache `sync; ehb` + `memcpy()` return.

---

## 5. Backdoors, Telemetry & Malicious Code Audit

- Searched all added/modified files (`origin/main..HEAD` + Phase 3 diffs) and upstream feed manifest:
  - **Telemetry / Call-home:** None. `luci-theme-proton2025` GitHub version-check JS removed; no analytics, cron phone-home, or unauthorized remote endpoints exist.
  - **Hardcoded Credentials / SSH Keys:** None added; `99-wr1500-hardening` preserves OpenWrt unprovisioned LAN-only setup.
  - **Binary Firmware Blobs:** Only the two upstream-fork Wi-Fi firmwares remain: `package/firmware/rtw8197g-firmware/files/rtw8197g_fw.bin` (`60,368` B) and `package/firmware/rtw8832br-firmware/files/rtw8832br_fw.bin` (`951,288` B), required by `kmod-rtw88-8197ge` and `kmod-rtw89-8852ce` (unmodified vs `tdrkDev/OpenWRT-WR1500` upstream fork; verified binary provenance beyond fork diff requires vendor hash comparison).
