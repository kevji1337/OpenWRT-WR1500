# Audit Handoff V3 — Independent Verification Dossier (`OpenWRT-WR1500`)

- **Original Fork Base (`tdrkDev`):** `72e80657cd92c0a98a6c2664ac4745ff433b054f` (upstream OpenWrt ancestor: `220866c5cf`)
- **Phase 2 End Commit:** `0038ed8be5` (after code build commit `94ce869aa15fd7c0d6ceb1ba7de0d4478863e79f`)
- **Phase 3 Verified Code & CI Build Commit:** `7420e785b8290438196fe30bc8172f0c87be8790`
- **CI Run (Full Clean Build Pass 1 + Pass 2 + Netns + Static):** [`48572943216`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48572943216)
- **Fork Repository & Branch:** `https://github.com/kevji1337/OpenWRT-WR1500` (`audit/firmware-hardening`)

---

## 1. Phase 3 Defect Closures vs Phase 2 Independent Audit Findings

| Phase 2 Audit Gap | Phase 3 Resolution (`0038ed8be5..7420e785b8`) | Verification Evidence |
|---|---|---|
| `recovery_install.py --dry-run` missing; SHA-256 optional; weak board check | Implemented offline `--dry-run` (zero sockets/I/O), mandatory `--sha256sums` verification (`--allow-unverified` opt-in error guard), strict `fwtool` `supported_devices` (`cudy,wr1500` + `R76`), `OEM_BOOT` + `uImage` + `squashfs` + partition bound checks, and explicit refusal of `sysupgrade`/`initramfs`/`L101` (`e653387a01`) | `13/13` unit + localhost UDP TFTP tests; verified against `48572943216` `recovery.bin` (`exit 0`), `sysupgrade.bin` (`exit 1`), and `initramfs-kernel.bin` (`exit 1`) |
| `OEM_BOOT` in stock images only unverified claim | Inspected official `WR1500-R76-2.3.14` (`15,184,116` B, SHA-256 `15244ec9...`), `WR1500-R76-2.3.1` (`15,331,571` B), and `L101` `mid-flash` (`afbdcd30...`), confirming exact headers, offsets, and documented step-by-step Windows/Linux rollback in `ROLLBACK.md` | [`ROLLBACK.md`](ROLLBACK.md) |
| VPN Kill Switch coupled to `inet fw4` (`verify-profile.sh` syntax-only) | Replaced `smartdns`/`pbr` with self-contained `wr1500-vpn` (`73e6100316`–`e5a120c786`): independent **`inet wr1500_vpn`** table (policy survives `fw4 restart/flush`), `iif lo` router policy routing, atomic `ip rule` (`80,90,100,101,110,111,120,121`), `wg` endpoint refresh on WAN flap, `dnsmasq-full` `nftset`, DoT/DoQ + IPv6 leak blocking, IDN Punycode normalization | [`VPN_ARCHITECTURE.md`](VPN_ARCHITECTURE.md), [`VPN_TEST_REPORT.md`](VPN_TEST_REPORT.md), `29/29` netns PASS (`0` leaks) in CI `48572943216` |
| Missing 3-mode LuCI VPN UX | Built lightweight standard-JS `luci-app-wr1500-vpn` (`split`, `full`, `direct` + rules CRUD, priorities, comments, conflict validation, live `wg` status + handshake/bytes + Kill Switch state + confirmation guard before `direct`) | `VPN_ARCHITECTURE.md`, `VPN_TEST_REPORT.md` (CI `S25`–`S29`) |
| `CONFIG_VERSIONOPT` dropped (`CONFIG_IMAGEOPT=n`) & PIE ASLR partial | Fixed `CONFIG_IMAGEOPT=y` + `CONFIG_VERSIONOPT=y`, `CONFIG_PKG_ASLR_PIE_REGULAR=y` (`040f6075d2`) | `resolved.config`, `BUILD_REPORT.md` |
| Phase 2 SBOM SHA-256 mismatch (`b8f60ec6` vs `0fdc3a63`) | Identified `json.dumps(..., indent=2)` reformatting as root cause; replaced [`SBOM.cdx.json`](SBOM.cdx.json) with byte-for-byte verbatim CI CycloneDX file (`d6827bdb...`) | [`BUILD_REPRODUCIBILITY.md`](BUILD_REPRODUCIBILITY.md) |
| Two-pass reproducibility unverified | Ran parallel clean two-pass CI (`repro-pass-1` AWS vs `repro-pass-2` Azure), confirming bit-identical metadata/SBOM/sizes and documenting kernel/signing-key payload delta honestly | [`BUILD_REPRODUCIBILITY.md`](BUILD_REPRODUCIBILITY.md) |

---

## 2. Kernel, Drivers, Hardware & Security Re-Verification Summary

- **Phase 1 & 2 Kernel / Wi-Fi / Ethernet / Flash Fixes Retained & Re-Verified (`7420e785b8`):**
  - Kernel compilation: **`0` C compiler warnings** (`audit/phase3-artifacts/logs_target_linux_compile.txt`), `CONFIG_KERNEL_STACKPROTECTOR_STRONG=y`, `CONFIG_KERNEL_KALLSYMS=y`.
  - No 1.2 GHz overclock enabled by default (`1000 MHz` stock PLL retained; `HARDWARE_VALIDATION.md` details thermal/bench checks).
  - MTD `firmware` partition `0x40000`–`0xfe0000` (`16,384,000` B) never touches `u-boot` (`0x0`), `cfg` (`0x20000`), `bdinfo` (`0x30000`), `reserved` (`0xfe0000`), or `cpuclk` (`0xff0000`). Built `recovery.bin` payload (`9,175,099` B) + SquashFS leaves `~6.87 MiB` headroom.
  - `rtl8197f_nat` / hardware flow offloading kept **disabled by default** in `99-wr1500-hardening` to preserve `wr1500-vpn` nftables Kill Switch and routing guarantees.
  - Known remaining kernel/CVE risks (`CVE-2026-139281` IPv6 conntrack reassembly unpatched in `6.18.52`, architectural DNS/CDN/DoH limits, and non-reproducibility of compressed binaries with ephemeral keys) are documented transparently in [`VULNERABILITY_REPORT.md`](VULNERABILITY_REPORT.md) and [`SECURITY_HARDENING.md`](SECURITY_HARDENING.md).

---

## 3. Complete Index of Phase 3 Deliverables

| Artifact | Purpose |
|---|---|
| [`RELEASE_FINAL.md`](RELEASE_FINAL.md) | Executive release summary, classifications, verdict, and direct links |
| [`AUDIT_HANDOFF_V3.md`](AUDIT_HANDOFF_V3.md) | This independent verification index |
| [`AUDIT_CHANGES_PHASE3.patch`](AUDIT_CHANGES_PHASE3.patch) | Complete clean UTF-8 unified diff for Phase 3 (`0038ed8be5..7420e785b8`, `171,372` B, 21 files) |
| [`AUDIT_CHANGES_FULL.patch`](AUDIT_CHANGES_FULL.patch) | Complete clean binary/UTF-8 diff from upstream OpenWrt `220866c5cf` to `7420e785b8` (`2,395,022` B, 154 files) |
| [`BUILD_REPORT.md`](BUILD_REPORT.md) | Toolchain, resolved config, artifact sizes, flash headroom, SHA-256s, compiler warnings |
| [`BUILD_REPRODUCIBILITY.md`](BUILD_REPRODUCIBILITY.md) | Pass 1 vs Pass 2 exact byte comparison + Phase 2 SBOM discrepancy root cause |
| [`SECURITY_HARDENING.md`](SECURITY_HARDENING.md) | Threat model, default-secure config, LuCI/SSH/WAN isolation, firewall boundaries |
| [`VPN_ARCHITECTURE.md`](VPN_ARCHITECTURE.md) | PPPoE + WireGuard + Split Tunneling + DNS security + fail-closed Kill Switch architecture |
| [`VPN_TEST_REPORT.md`](VPN_TEST_REPORT.md) | 29-scenario automated netns packet-capture & leak test results (`0` leaks) |
| [`PERFORMANCE_REPORT.md`](PERFORMANCE_REPORT.md) | 128 MiB RAM / 16 MiB Flash / single-core MIPS analysis & resource optimizations |
| [`VULNERABILITY_REPORT.md`](VULNERABILITY_REPORT.md) | Grype/Trivy SBOM audit, primary CVE triage, `CVE-2026-139281` notice, supply chain audit |
| [`HARDWARE_VALIDATION.md`](HARDWARE_VALIDATION.md) | Mandatory on-device bench test plan, RTL8197F/RTL8832BR/RTL8367RB checks |
| [`ROLLBACK.md`](ROLLBACK.md) | MTD layout verification, stock R76 image verification, Windows/Linux recovery & rollback guide |
| [`RELEASE_CHECKLIST.md`](RELEASE_CHECKLIST.md) | Gate-by-gate checklist separated by verification level |
| [`SBOM.cdx.json`](SBOM.cdx.json) | Untouched CI CycloneDX SBOM (`25,937` B, `d6827bdb...`) |
| [`resolved.config`](resolved.config) | Full `make defconfig` output (`278,225` B, `5433bd76...`) |
| [`sha256sums`](sha256sums) | Original CI `repro-pass-1` checksums (`855ba9ae...`) |
| [`openwrt-wr1500-hardened-snapshot-r36722-7420e785b8-realtek-rtl8197f-cudy_wr1500.manifest`](openwrt-wr1500-hardened-snapshot-r36722-7420e785b8-realtek-rtl8197f-cudy_wr1500.manifest) | Embedded 189-package runtime manifest (`5,977` B, `6878936f...`) |
| [`audit/phase3-artifacts/`](audit/phase3-artifacts/) | Verbatim CI logs (`build.log`, `compiler_warnings.txt`, `cppcheck.txt`, `shellcheck.txt`, `netns_test_results.json`, `grype-summary.txt`, `trivy-sbom.txt`, `profiles.json`, etc.) |
| [`tools/wr1500-installer/`](tools/wr1500-installer/) | Verified recovery validator/TFTP installer + `tftp.sh` / `tftp.bat` + `13/13` unit tests |
| [`tests/netns/run_vpn_tests.py`](tests/netns/run_vpn_tests.py) | Standalone 29-scenario Linux network-namespace WireGuard leak suite |
