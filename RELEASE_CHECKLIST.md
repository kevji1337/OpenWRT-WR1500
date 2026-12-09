# Release Readiness Checklist — OpenWRT-WR1500 (`94ce869aa1`)

**Overall Verdict:** **`NO-GO` for unattended daily production** | **`CONDITIONAL GO` ONLY as an Experimental Bench Build** after completing Pre-Flash Gate (`WR-STOCK-2.3.10` verification) and full `HARDWARE_VALIDATION.md` bench suite.

---

## A. Confirmed by Automated & Local Tests

- [x] **TFTP installer & emulator test suite (`tools/wr1500-installer/`):** `10/10` Python unit tests passed (`unittest discover`, including localhost UDP TFTP emulator, IP source check, duplicate ACK drain, size limit, `OEM_BOOT`, SHA-256 verification) — verified locally (`0.321s`) and in GitHub Actions run `48257088832`.
- [x] **Patch series integrity & apply test:** `149` patches verified for unified diff hunk counts (`PATCH_CHECK errors=0`); all `30` `subsys/rtl` patches dry-applied cleanly against `backports-7.2`; `make target/linux/prepare` & `make package/kernel/mac80211/prepare` succeeded with `set -o pipefail` in CI `48257088832`.
- [x] **Full OpenWrt Linux Firmware Compilation (`48257088832`, commit `94ce869aa1`):**
  - Built `openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin` (**10,944,571 B**, SHA-256 `de22f547bc51429c8070addc3c9a87c62623ca1e8922aa17aedb3752898344d0`).
  - Built `openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-sysupgrade.bin` (**10,748,177 B**, SHA-256 `9a519377c1283c446b9bc766362ae8369bbdabb60139dc69595e3d9fdfab89c3`).
  - Built `openwrt-realtek-rtl8197f-cudy_wr1500-initramfs-kernel.bin` (**10,281,031 B**, SHA-256 `545ddadbece7116fccbcfe09ed3c00726c10768fc3ce41f86e8b1fdf40ecf85a`).
  - Baseline comparison image (`72e80657cd`, CI `48170062406`) also built cleanly (`9,633,851 B` recovery / `9,437,459 B` sysupgrade).
- [x] **Built Recovery Header & SHA-256 Check:** Downloaded hardened `recovery.bin` verified locally with `recovery_install.py` (`OEM_BOOT` at `0x1FC00`, payload `10,747,963 B` < `16,384,000 B`, matches `sha256sums`).
- [x] **Kernel ABI & Package Manifest Consistency:** Hardened `kernel 6.18.52~900b89f5acdee095e51c94eedaf30f94-r1` matches `packages.adb` (`86` pkgs) and `profiles.json`; `dnsmasq-full 2.93-r3` with `-DHAVE_NFTSET` confirmed; `luci-theme-proton2025` & `custom-feed` absent.
- [x] **`nftables` Kill Switch Syntax (`sudo nft -c -f`):** Passed cleanly in CI `48257088832`.
- [x] **Build Tools Check (`realtek-cvimg.py`, `sh -n`):** Passed locally and in CI `48257088832`.

---

## B. Confirmed by Static Analysis

- [x] **`cppcheck` (`48257088832`):** Checked `rtl8197f_eth.c`, `rtl8197f_nat.c`, `spi-realtek-spic.c`, `rtl819x_wdt.c`, `pcie-realtek.c`, `rt-loader/src/memory.c`, `cudy-bdinfo-read.c`. Zero bugs in our patches; caught original `memcpy()` missing `return` in `rt-loader/src/memory.c:99` (fixed in `e8d7a3c121`).
- [x] **Cross-Compiler Diagnostics (`GCC 14.4.0`):** `0` C compiler warnings in `logs/target/linux/compile.txt`, `logs/package/kernel/mac80211/regular/compile.txt`, `cudy-bdinfo-read`, `luci-app-cpuclk`, `libubox`.
- [x] **`shellcheck` (`48257088832`):** `0` warnings on `tftp.sh`, `99-wr1500-hardening`, `04_defaults`, and `verify-profile.sh`.
- [x] **Resolved `.config` Audit:** Confirmed `KERNEL_CC_STACKPROTECTOR_STRONG=y`, `KERNEL_KALLSYMS=y`, `PKG_CC_STACKPROTECTOR_STRONG=y`, `PKG_FORTIFY_SOURCE_2=y`, `PKG_RELRO_FULL=y`, `SIGNED_PACKAGES=y`, `SIGNATURE_CHECK=y`, `JSON_CYCLONEDX_SBOM=y`.

---

## C. Requires Physical Hardware Validation (Unverified on Silicon)

- [ ] Real boot on **Cudy WR1500 V1.0 EU** + `/dev/mtd0..mtd4` backup verification.
- [ ] First-boot Wi-Fi disabled state + LAN HTTPS LuCI/SSH setup flow.
- [ ] `rtw88` (2.4 GHz) & `rtw89` (5 GHz) multi-STA stability, `rx_tag_late`/`rx_tag_dropped` under load, and `mac80211` `ps_buffer` debugfs telemetry (`WR-01`, `WR-02`, `WR-04`).
- [ ] Thermal behavior, `SOFTLOCKUP_PANIC` stability, WPS 1000 MHz failsafe (`300-05`), and `pcie-realtek.c` (`WR-13`) fault behavior under continuous load.
- [ ] `rtl8197f_eth.c` TX TSO/checksum & `rtl8365mb` port mapping at Gigabit line rate.
- [ ] PPPoE + WireGuard + `pbr` (`dnsmasq-full` `nftset`) + `90-wr1500-vpn-killswitch.nft` live leak testing (`tcpdump` WAN on tunnel drop / `fw4` reload / PPPoE flap) and `iperf3` MIPS throughput measurement.
- [ ] `sysupgrade` preservation across reboots and verified TFTP rollback to stock Cudy `2.3.10`.

---

## D. Could Not Be Verified / Remaining Blockers

- [ ] **Stock `WR1500-R76-2.3.10-20251215-170019-flash.zip` Recovery Compatibility:** Vendor `.zip` was NOT downloaded or checked for `OEM_BOOT` at `0x1FC00` (must be checked before flashing OpenWrt).
- [ ] **Two-Pass Reproducibility & Self-Hosted APK Repo:** Single-pass build verified; two identical rebuilds were not run to save CI minutes, and `CONFIG_VERSIONOPT` was dropped because `CONFIG_IMAGEOPT=y` wasn't set (image stays isolated from `tdrk.dev`, using ephemeral CI signing key).
- [ ] **Unmitigated Hardware NAPT Bypass (`WR-03`) if Manually Enabled:** `flow_offloading_hw` stays off in hardened config; never turn it on with multi-subnet/VPN/Kill Switch setups.
- [ ] **Known 2026 Upstream CVEs in Snapshot Components:** Kernel `6.18.52` (`CVE-2026-139281` mitigated in VPN profile via IPv6 block), `dnsmasq 2.93` (`CVE-2026-4892`, `CVE-2026-12725`), `mbedtls 3.6.7`, `openssl 3.5.8` — run Trivy/Grype on `SBOM.cdx.json` and pull upstream package security bumps before long-term WAN deployment.
- [ ] **`WR-15` Residual Edge Cases:** `purge_old_ps_buffers()` 1-frame-per-STA limit / `bc_buf` and `101` DT probe `kfree(sband)` / `-EPROBE_DEFER` left conservatively unchanged without hardware testing.
