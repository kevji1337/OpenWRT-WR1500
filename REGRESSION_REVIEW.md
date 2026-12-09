# Regression & Patch Verification Review

- **Audit Branch:** `audit/firmware-hardening`
- **Phase 1 Base -> Phase 2 Verified Tip:** `7df44c8ed6` -> `94ce869aa1`
- **Build Comparison:** Baseline `72e80657cd` (CI `48170062406`) vs Hardened `94ce869aa1` (CI `48257088832`)

---

## 1. Regressions Caught & Fixed During Phase 2

1. **`110-wifi-rtw88-pci-support-WLAN-MACs-integrated-in-a-SoC.patch` (`Hunk #22 FAILED at 699`)**
   - **Introduced in:** Phase 1 commit `b400f27378`.
   - **Cause:** Replacing the final line of Hunk #22 (`rtw_warn(...)` -> `dev_warn_ratelimited(...)`) left 0 trailing context lines in a non-EOF hunk of `drivers/net/wireless/realtek/rtw88/pci.c`. GNU `patch` failed when applying `backports-7.2`.
   - **Missed initially because:** Windows lacked `quilt`/`patch` + `backports-7.2`, and the first CI draft lacked `set -o pipefail` on `make ... | tee`.
   - **Fix (`87d254db36`, `0f5e116700`):** Added 3 trailing context lines (`rtwpci->rx_tag = (rtwpci->rx_tag + 1) % RX_TAG_MAX;\n}`), verified locally against extracted `backports-7.2` (`0` rejects across 30 patches), and confirmed green `make package/kernel/mac80211/prepare` + `compile` with `set -o pipefail` in CI `48257088832`.

2. **Speculative Tuning Reverted (`RTW89_PCI_RX_TAG_RETRY` `100` -> `16`)**
   - **Cause:** Phase 1 reduced retry loop iterations in `128-...patch` from `100` (`~300` us max theoretical bound) to `16` without physical hardware bus-latency profiling.
   - **Fix (`835f17d5cb`):** Restored `100` so NAPI isn't forced into 1-jiffy timer deferrals on borderline PCIe DMA completions.

3. **`105-...patch` Unlocked DFS Config Read**
   - **Cause:** `rtw89_dfs_set_region()` previously evaluated `radar && dfs->types` after releasing `dfs->lock`.
   - **Fix (`835f17d5cb`):** Captured `bool rpt_en = radar && dfs->types;` inside `dfs->lock`.

4. **`rt-loader/src/memory.c:99` Non-void `memcpy()` Missing `return`**
   - **Cause:** Upstream fork bug surfaced by `cppcheck` (`[missingReturn]`). Any caller chaining `memcpy()` return value invoked undefined behavior on MIPS o32 (`$v0`).
   - **Fix (`e8d7a3c121`):** `return memmove(dst, src, count);`.

5. **ShellCheck `SC2086` in `tools/wr1500-installer/tftp.sh`**
   - **Cause:** Unquoted `$EXTRA` broke paths containing spaces.
   - **Fix (`e8d7a3c121`):** Switched to `set -- --sha256sums "$DIR/sha256sums" "$@"` and quoted `"$@"`.

---

## 2. Potential Runtime Regressions Still Requiring Hardware Validation

1. **Kernel Size & Hardening Overhead (`+1.25 MiB` Image Delta):**
   - `squashfs-recovery.bin` grew from `9,633,851` B (baseline) to `10,944,571` B (hardened) due to `KALLSYMS`, `STACKPROTECTOR_STRONG`, `FORTIFY_SOURCE=2`, `dnsmasq-full`, `luci-ssl`, Russian LuCI i18n, `iperf3`, `tcpdump-mini`, and `kmod-sched-cake`.
   - **Impact check:** Still leaves **5,439,429 B (~5.19 MiB)** below the `16,384,000` B (`0xFA0000`) `firmware` partition limit (`profiles.json`). Runtime RAM pressure under 128 MiB with `dnsmasq-full` + `smartdns` + `pbr` + `uhttpd` HTTPS must be measured on hardware (`free -m`).
2. **`KERNEL_BOOTPARAM_SOFTLOCKUP_PANIC=y` & `KERNEL_DETECT_HUNG_TASK=y`:**
   - Intentional hardening so silent SoC/driver lockups trigger `ramoops` + watchdog reboot instead of silently blackholing network traffic; requires soak testing to verify `softlockup` does not false-trigger under peak 500 Mbps / 5 GHz load on 1-core 1000 MHz MIPS.
3. **`board.d/04_defaults` Wi-Fi Disabled by Default:**
   - Deliberate security change: initial configuration occurs strictly over wired LAN Ethernet (`192.168.1.1`) rather than broadcasting an open-passwordless-root router over pre-printed Wi-Fi credentials. Requires user documentation awareness.
4. **`CONFIG_VERSIONOPT` Dropped Because `# CONFIG_IMAGEOPT is not set`:**
   - Verified in `48257088832` `ci-reports/resolved.config`: `CONFIG_VERSIONOPT=y` and `CONFIG_VERSION_REPO=""` in `configs/cudy_wr1500_hardened.config` were cleared by `make defconfig` because `CONFIG_IMAGEOPT=y` was omitted (and `include/version.mk` defaults empty `VERSION_REPO` to `https://downloads.openwrt.org/snapshots`). While `packages.tdrk.dev` and `luci-theme-proton2025` are completely removed and kernel ABI is isolated (`vermagic: 900b89f5acdee095e51c94eedaf30f94`), offline/self-hosted APK users should set `CONFIG_IMAGEOPT=y` in future image builds or remove `/etc/apk/repositories.d/distfeeds.list` on first boot.
5. **`010-jshn` Whitelist `[A-Za-z0-9_.:-]`:**
   - Any OpenWrt script relying on spaces, slashes, or brackets in JSON keys parsed via `jshn -r` will now see `_` instead. Static callers reviewed (`board_config`, `network`, `wifi-scripts` use alphanumeric/underscore/dot keys), but full runtime boot check (`ubus`/`procd`/`netifd`) must confirm zero errors in `logread`.
