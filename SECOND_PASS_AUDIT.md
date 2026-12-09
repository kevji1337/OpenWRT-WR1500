# Second-Pass Adversarial Audit — OpenWRT-WR1500 (`audit/firmware-hardening`)

- **Target device:** Cudy WR1500 V1.0 EU (`cudy,wr1500`, `R76`, Realtek RTL8197FH-VE5-CG, 1-core MIPS 24Kc 1000 MHz, 128 MiB DDR2, 16 MiB SPI-NOR).
- **Fork repository:** `https://github.com/kevji1337/OpenWRT-WR1500`
- **Baseline commit (`main`):** `72e80657cd92c0a98a6c2664ac4745ff433b054f`
- **Phase 1 end commit:** `7df44c8ed6`
- **Verified hardened build commit:** `94ce869aa15fd7c0d6ceb1ba7de0d4478863e79f` (CI run [`48257088832`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48257088832))

---

## 1. Scope of Second-Pass Adversarial Review

Phase 2 re-examined every commit produced in Phase 1 under adversarial assumptions ("assume my own fix introduced a regression or masked an edge case"), verified compilation and patch application in a real Linux OpenWrt build environment (`ubuntu-24.04`), resolved the remaining blockers (`WR-03`, `WR-11`–`WR-16`), and added verified first-boot, recovery-installer, and optional VPN/PBR kill-switch tooling.

---

## 2. Adversarial Audit of Phase 1 Fixes

### 2.1 `rtw89` RX Ring, DMA Coherency & NAPI Budget (`128-...patch`)
- **Reviewed paths:** `rtw89_pci_rx_tag_wait()`, `rtw89_pci_sync_skb_for_device_and_validate_rx_info()`, `rtw89_pci_rxbd_deliver_skbs()`, `rtw89_pci_napi_poll()`.
- **Adversarial findings:**
  1. **Unbenchmarked `RTW89_PCI_RX_TAG_RETRY` change (`100 -> 16`):** Phase 1 lowered `RTW89_PCI_RX_TAG_RETRY` from `100` to `16` (`83%` reduction) without real MIPS 24Kc DMA timing telemetry. On non-coherent MIPS 24Kc (`CONFIG_DMA_NONCOHERENT=y`), reducing inline cache-invalidate retries risks shifting normal PCIe 1.1 Gen1 write-posting latencies into 1-jiffy NAPI polling deferrals (`rx_tag_wait == true` -> `return budget`). **Action (`835f17d5cb`):** Reverted `RTW89_PCI_RX_TAG_RETRY` back to the fork's `100` until live counters (`rx_tag_late`, `rx_tag_dropped`) are benchmarked on physical hardware.
  2. **RX ring advancement on permanent tag timeout (kept):** In `rtw89_pci_rxbd_deliver_skbs()`, skipping a permanently dead descriptor (`rtw89_pci_sync_skb_for_device()` -> `rtw89_pci_rxbd_increase(rx_ring, 1)` -> free/reset `diliver_skb` / `diliver_desc.ready = false` -> `return 1`) prevents infinite `wp` wedge without touching the caller's DMA ownership invariant. Must still be stress-tested under heavy 5 GHz traffic on hardware.
  3. **Zero cache-line sync on retry (`kept`):** Calling `dma_sync_single_for_device(..., min(len, dma_get_cache_alignment()), DMA_FROM_DEVICE)` before retrying avoids stale L1 D-cache lines since `dma_sync_single_for_cpu(..., DMA_FROM_DEVICE)` is a no-op on non-prefetch MIPS 24Kc.

### 2.2 `rtw89` Workqueues, DFS & TX SKB Cleanup (`122`, `124`, `105`)
- **Finding in `105-...patch` (`rtw89_dfs_set_region`):** Phase 1 correctly moved `rtw89_dfs_hw_rpt()` outside `spin_lock_bh(&dfs->lock)` (avoiding sleeping/H2C wait inside atomic bh lock), **but** re-read `radar && dfs->types` *after* releasing `dfs->lock`, creating a minor TOCTOU read outside the lock. **Action (`835f17d5cb`):** Computed and cached `bool rpt_en = radar && dfs->types;` under `dfs->lock` (`dfs->rpt_en = rpt_en`), then passed the local `rpt_en` after unlocking.
- **Reviewed `122` & `124`:** `cancel_delayed_work_sync(&rtwdev->txq_reinvoke_work)` before `cancel_work_sync(&rtwdev->txq_work)` prevents `txq_work` from being re-scheduled mid-teardown; `ieee80211_free_txskb()` in `roc_queue` properly accounts mac80211 TX status / frame tracking.

### 2.3 `rtw88` 2.4 GHz Patch Apply Defect Discovered by Real Build (`110`, `114`)
- **Confirmed Phase 1 regression caught during CI build (`48170062406`):** Phase 1's edit in `package/kernel/mac80211/patches/rtl/110-wifi-rtw88-pci-support-WLAN-MACs-integrated-in-a-SoC.patch` (`Hunk #22`, `rtw_pci_dma_check`) converted the last line of the hunk (`rtw_warn(...)` -> `dev_warn_ratelimited(...)`) leaving **0 trailing context lines** in a mid-file hunk. GNU `patch` rejected `Hunk #22 FAILED at 699` against `backports-7.2/drivers/net/wireless/realtek/rtw88/pci.c`! (And the first CI run masked the non-zero exit due to `| tee` without `set -o pipefail`).
- **Action (`87d254db36`, `0f5e116700`):** Restored 3 trailing context lines (`rtwpci->rx_tag = ...; }`), verified locally against extracted `backports-7.2` with GNU `patch` (`0` failures across all 30 `subsys`/`rtl` patches), enabled `set -o pipefail` in CI, and proved clean patching + zero-warning compilation in CI run `48257088832`.

### 2.4 `mac80211` Power-Save Buffer Accounting (`393`)
- **Reviewed lock ordering & atomics:** `purge_old_ps_buffers()` now holds `spin_lock_irqsave(&sta->ps_lock, flags)` solely around `skb_dequeue`, `skb_queue_len`, and `atomic_sub` of `sta->ps_tx_buf_bytes` / `local->ps_buf.bytes`, unlocking *before* `ieee80211_free_txskb()`. No lock inversion with `ieee80211_sta_ps_deliver_wakeup()` or TX path exists; `dropped`, `purged`, `expired` are `atomic_t`.

### 2.5 Ethernet, Hardware NAT, DSA, SPIC & Early Clock (`rtl8197f_eth.c`, `rtl8197f_nat.c`, `spi-realtek-spic.c`, `300-05`, `rt-loader/src/memory.c`)
- **Static analysis (`cppcheck`) caught 1 bug in `rt-loader/src/memory.c:99`:** Original non-void `void *memcpy(void *dst, const void *src, size_t count)` called `memmove(dst, src, count);` without `return` (`[missingReturn]`). **Fixed in `e8d7a3c121`:** `return memmove(dst, src, count);`.
- **`rtl8197f_eth.c`, `rtl8197f_nat.c`, `spi-realtek-spic.c`, `300-05`, `cudy-bdinfo-read.c`:** Inspected via `cppcheck` (`0` correctness errors in our paths) and cross-compiled cleanly with GCC 14.4.0 (`0` compiler warnings). Still require hardware validation on real silicon.

---

## 3. Resolution Status of Blocking Issues (`WR-03`, `WR-11`–`WR-16`)

| ID | Description | Resolution in Phase 2 | Status |
|---|---|---|---|
| **WR-03** | Hardware NAPT (`rtl8197f_nat.c`) outbound hash/ARP route bypasses `nftables`/`conntrack` between active sessions/subnets | ASIC limitation cannot be safely altered without full SWCORE docs/hardware. Default firmware now forces `flow_offloading='0'` and `flow_offloading_hw='0'` (`99-wr1500-hardening`), and `profiles/wr1500-vpn-pbr/verify-profile.sh` blocks enabling offload. | **Mitigated by policy/config** (ASIC bug remains if manually enabled) |
| **WR-11** | Disabled `STACKPROTECTOR` and `KALLSYMS` in baseline release build | Enabled `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y`, `CONFIG_KERNEL_KALLSYMS=y`, `CONFIG_PKG_CC_STACKPROTECTOR_STRONG=y`, `CONFIG_PKG_FORTIFY_SOURCE_2=y`, `CONFIG_PKG_RELRO_FULL=y` in `configs/cudy_wr1500_hardened.config` and verified in `resolved.config` (`48257088832`). | **Fixed & build-verified** |
| **WR-12** | `010-jshn-keep-key-names-when-loading-JSON.patch` passed arbitrary chars except `'` into `eval` | (`835f17d5cb`) Restricted key pass-through to `[A-Za-z0-9_.:-]` whitelist, replacing other characters with `_`. Compiled cleanly in `libubox`. | **Fixed & build-verified** (runtime `board.json`/`procd` validation needed) |
| **WR-13** | `pcie-realtek.c` defaults `panic_on_link_down=1` | Kept default `1` conservatively because RTL8197F SoC bus hangs permanently on unpowered PCIe MMIO reads; documented runtime module option `pcie_realtek.panic_on_link_down=0` for diagnostics only. | **Conservative retention (documented)** |
| **WR-14** | Unreproducible `/home/tdrk/openwrt/stock/custom-feed`, unpinned `feeds.conf.default`, `luci-theme-proton2025`, third-party `packages.tdrk.dev` repo | Pinned all 5 feeds to exact SHAs in `feeds.conf.default`; removed `custom-feed` & `proton2025`; enabled `SIGNED_PACKAGES=y` & `SIGNATURE_CHECK=y`; built signed `packages.adb` with unique `vermagic` (`900b89f5...`). **Honest caveat:** `make defconfig` dropped `CONFIG_VERSIONOPT=y` because `CONFIG_IMAGEOPT=y` was not set, so `VERSION_REPO` fell back to `downloads.openwrt.org/snapshots` (which has no `realtek/rtl8197f` kmods and fails APK signature check cleanly against ephemeral build key). | **Substantially fixed** (`IMAGEOPT` note documented) |
| **WR-15** | `393` `purge_old_ps_buffers()` max-1-frame/STA & `bc_buf`; `101` missing `kfree(sband)`/`-EPROBE_DEFER` | Left unchanged conservatively to avoid regressions in mac80211 multicast buffering or DT band parsing without hardware tests. | **Open / Low-Medium (documented)** |
| **WR-16** | `recovery_install.py` & `docs` wrapper issues (LAN vs WAN mismatch, no SHA-256/OEM_BOOT/size checks, no dup ACK handling, IP check) | Created `tools/wr1500-installer/` (`recovery_install.py`, `tftp.sh`, `tftp.bat`, `test_recovery_install.py`) with full validation, RFC 1123 dup-ACK fix, 10/10 unit/emulator tests passing locally and in CI. | **Fixed & test-verified** |

---

## 4. CVE Applicability Review (Hardened Manifest Components)

Versions verified from `openwrt-realtek-rtl8197f-cudy_wr1500.manifest` & `SBOM.cdx.json` (`203` image components):

- **Linux Kernel `6.18.52`:** Public 2026 advisories reference `CVE-2026-139281` (CVSS 9.1, `net/ipv6/netfilter/nf_conntrack_reasm.c` / IPv6 reassembly bypass fixed in `6.18.65`). **Mitigation:** No kernel rebase was performed in this audit to keep ABI/patch stability; in the hardened VPN/PBR profile (`profiles/wr1500-vpn-pbr`), IPv6 forwarding/WAN exposure is disabled at both UCI (`ipv6=0`) and `nftables` (`meta nfproto ipv6` drop before ct) to close this exposure path. Other `6.18.52`->`6.18.65+` CVEs remain unpatched upstream maintenance deltas.
- **`dnsmasq-full` `2.93-r3`:** `CVE-2026-4892` and `CVE-2026-12725` reported against `2.93`. **Mitigation:** `dnsmasq` is bound behind LAN firewall rules (`wan` zone `input=REJECT`), `dnsmasq-full` adds DNSSEC/nftset capability; upgrading `dnsmasq` package beyond `r3` requires refreshing the pinned `openwrt` snapshot or backporting upstream patches.
- **`libmbedtls21` `3.6.7-r1` (`CVE-2026-25832`) / `libopenssl3` `3.5.8-r3` (`CVE-2026-63075`):** Present in release snapshot; administrative TLS interfaces (`uhttpd`) are restricted to LAN (`wan` `REJECT`), limiting external exposure.
- **`apk-mbedtls` `3.0.5-r4`, `dropbear` `2026.94-r2`, `busybox` `1.38.0-r3`, `firewall4` `2025.03.17`, `nftables-json` `1.1.6-r4`, `wireguard-tools` `1.0.20260223-r2`:** Current 2026 snapshot versions; automated NVD/Grype SBOM scanning against `SBOM.cdx.json` should be run before any production deployment.
