# Release Readiness Checklist — OpenWRT-WR1500 (`7420e785b8`)

- **Target Hardware:** Cudy WR1500 V1.0 EU (`R76`, Realtek RTL8197FH-VE5-CG, MIPS 24Kc 1000 MHz, 128 MiB DDR2, 16 MiB SPI-NOR, RTL8367RB-VC switch, RTL8197G 2.4 GHz + RTL8832BR(E) 5 GHz)
- **Evaluated Build:** Commit `7420e785b8290438196fe30bc8172f0c87be8790` ([CI Run `48572943216`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48572943216))
- **Final Verdict:** **`GO FOR HARDWARE TESTING`** (`CONDITIONAL GO` for controlled bench testing; **`NO-GO` for unattended 24/7 daily production** until hardware bench checks pass and `CVE-2026-139281` kernel backport is evaluated)

---

## 1. Static Verified

- [x] **Cross-compiler mitigations (`GCC 14.4.0`):** `logs_dnsmasq_full_compile.txt` and `logs_dropbear_compile.txt` confirm `-fstack-protector-strong`, `-D_FORTIFY_SOURCE=2`, `-Wl,-z,now -Wl,-z,relro`, `-specs=.../hardened-ld-pie.specs`; `resolved.config` confirms `CONFIG_KERNEL_STACKPROTECTOR_STRONG=y`, `CONFIG_KERNEL_KALLSYMS=y`, `CONFIG_IMAGEOPT=y`, `CONFIG_VERSIONOPT=y`, `CONFIG_SIGNATURE_CHECK=y`, `CONFIG_PACKAGE_dnsmasq-full=y`.
- [x] **Static analysis (`48572943216`):** `shellcheck` (`0` issues in `audit/phase3-artifacts/shellcheck.txt`), `cppcheck` (`0` custom C errors in `audit/phase3-artifacts/cppcheck.txt`), kernel compile logs (`0` C warnings in `logs_target_linux_compile.txt`, `0` C warnings in `wr1500-vpn`).
- [x] **Feed & APK isolation:** `packages.tdrk.dev` (`custom-feed`) and `luci-theme-proton2025` removed; all 5 feeds pinned by commit SHA in `feeds.conf.default` / `feeds.buildinfo`.
- [x] **Backdoor & Secret Scan:** Zero hardcoded SSH keys, zero hidden telemetry/cron/init scripts, and zero private signing keys in tracked git history or build artifacts.
- [x] **MTD Flash Boundaries & Stock Rollback Images Verified:** Official `WR1500-R76-2.3.14-20261125-184700-flash.bin` (`15,184,116` B, SHA-256 `15244ec9efc444f2fd959221b3389ab3f78a27d039d4007fdb8ad7e6b5c7251d`) and `WR1500-R76-2.3.1-20250328-195333-flash.bin` (`15,331,571` B) contain `OEM_BOOT` at `0x1FC00`, board ID `R76`, signature `cr6c`; `intermediate-WR1500-L101` rejected as `L101` without `OEM_BOOT`.

## 2. Build Verified

- [x] **Two Clean Parallel CI Builds (`48572943216`):**
  - `repro-pass-1` (`55m 37s`, AWS `ip-10-0-133-181`): `recovery.bin` **`9,371,707` B** (`69760db68c25c128...`), `sysupgrade.bin` **`9,175,329` B** (`cfe85d8f304ed6fc...`), `initramfs-kernel.bin` **`8,826,456` B** (`ef0468b739b1ee35...`).
  - `repro-pass-2` (`1h 1m 52s`, Azure `runnervmdxvd2`): `recovery.bin` **`9,371,707` B** (`3ceadc37536ca4ab...`), `sysupgrade.bin` **`9,175,329` B** (`851f5eda286a592b...`).
  - `7,208,671` bytes (~6.87 MiB) free space remaining inside the `16,384,000` B `firmware` partition for JFFS2 overlay.
- [x] **Deterministic Metadata & ABI:** Identical `config.buildinfo`, `feeds.buildinfo`, `version.buildinfo`, `resolved.config`, `vermagic` (`a7ec18b5a4fa9cd5438b46fc14848c22`), `.manifest` (`189` pkgs), and verbatim `SBOM.cdx.json` (`25,937` B, `d6827bdb58d501d6c001062e39250291cd76704fabcf2469b6918fe63fdc4a98`).

## 3. Automated Test Verified

- [x] **TFTP Recovery Installer (`tools/wr1500-installer/`):** `13/13` Python unit & localhost UDP TFTP emulator tests pass (`python -m unittest discover`). Verified directly on built CI `48572943216` images: `recovery.bin --dry-run` exits `0` with zero network packets; `sysupgrade.bin` and `initramfs-kernel.bin` are both rejected with exit `1`.
- [x] **Linux Network Namespaces VPN & Kill Switch Suite (`tests/netns/run_vpn_tests.py`):** **`29/29` scenarios PASSED (`0` WAN leaks)** in CI `48572943216` (`2m 16s`, `audit/phase3-artifacts/netns_test_results.json`), covering `wg0` up/down/endpoint unreachable/stale handshake, `apply` hot-reload, `fw4` restart & flush, dynamic WAN interface switch, PPPoE-style reconnect, WAN IP change, cold boot (`apply` after failure), DNS restart & TTL expiry (`dnsmasq-full` `nftset`), shared CDN IP split, TCP/UDP/QUIC, IPv6 block, DoT/DoQ block, invalid UCI rollback, DIRECT reachability across VPN failure, LAN/LuCI preservation, and atomic transitions between `split`, `full`, and `direct` modes.

## 4. Hardware Validation Required (Mandatory Bench Sign-Off)

- [ ] Pre-flash `cfg` (`mtd1`) and `bdinfo` (`mtd2`) dump via UART or first-boot SSH/LuCI (`cudy-bdinfo-read` + `dd` of `/dev/mtd0..5`).
- [ ] First-boot initial access over Ethernet (`https://192.168.1.1`), verify Wi-Fi disabled by default and root password onboarding works cleanly.
- [ ] Live `rtl8197f_eth` + `rtl8365mb` WAN/LAN port mapping, PPPoE authentication with ISP, and WireGuard tunnel establishment under real traffic.
- [ ] Real `rtw88` (`2.4 GHz`) and `rtw89` (`5 GHz` RTL8832BR) multi-client stability, `rx_tag` counters, thermal behavior (no 1.2 GHz overclock), and `128 MiB` RAM pressure under `500 Mbps` load / bufferbloat (`SQM` optional).
- [ ] Verified stock TFTP rollback test to `WR1500-R76-2.3.14-20261125-184700-flash.bin` (or `2.3.1`).

## 5. Unresolved / Explicitly Documented Limitations

- **Unpatched Kernel IPv6 Fragment Bug (`CVE-2026-139281`):** Linux `6.18.52` predates upstream `6.18.65` fix (`find_prev_fhdr` `u8` truncation in `nf_conntrack_reasm.c`). Mitigated in `wr1500-vpn` by blocking IPv6 forwarding (`family ip6`) and omitting `kmod-nf-conntrack6`, but OpenWrt kernel bump `>= 6.18.65` is required before long-term IPv6 WAN exposure.
- **Bit-for-Bit Binary Non-Reproducibility:** Clean builds on separate hosts produce identical metadata/sizes but differ in compressed `.bin` bytes (`SIGNING_KEY_STRATEGY=ephemeral_per_build` + kernel compression delta).
- **Trivy SBOM Blind Spot:** Trivy `0.69.3` skips OpenWrt CPE-only CycloneDX entries (`0` scanned).
- **DoH Port-443 & Shared CDN Limitation:** Standard DoH over TCP/443 cannot be separated from generic HTTPS solely by port rules without disabling browser/client DoH or using explicit resolver IPs; DIRECT/VPN domain overlap on shared CDN IPs follows conservative policy (`allow_direct` + TTL refresh).
