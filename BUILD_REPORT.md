# Firmware Build Report — Cudy WR1500 V1.0 (`rtl8197f`)

- **Repository:** `https://github.com/kevji1337/OpenWRT-WR1500`
- **Branch:** `audit/firmware-hardening`
- **Workflow:** [`.github/workflows/build-wr1500-audit.yml`](.github/workflows/build-wr1500-audit.yml)
- **Hardened Build Commit:** `94ce869aa15fd7c0d6ceb1ba7de0d4478863e79f` (`r36693-94ce869aa1`)
- **CI Run (Hardened + Static):** [`48257088832`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48257088832) — **SUCCESS**
  - `Static Analysis, Patch Checks & Installer Tests`: **43s** (`08:02:01Z`–`08:02:44Z`)
  - `Build Firmware (hardened)`: **48m 42s** (`08:02:53Z`–`08:51:35Z`)
- **CI Run (Baseline Reference):** [`48170062406`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48170062406) (`Build Firmware (baseline)` on `72e80657cd92c0a98a6c2664ac4745ff433b054f` — **SUCCESS**, 1h 19m 35s)

---

## 1. Toolchain, Kernel, and Pinned Feeds

Verified directly from CI `ci-reports/resolved.config`, `profiles.json`, `feeds.buildinfo`, and `openwrt-realtek-rtl8197f-cudy_wr1500.manifest`:

- **Target / Architecture:** `realtek/rtl8197f`, `mipsel_24kc`, `cudy_wr1500` (`["cudy,wr1500", "R76"]`)
- **Linux Kernel:** `6.18.52-r1` (`vermagic`: **`900b89f5acdee095e51c94eedaf30f94`**; baseline `vermagic`: `a9149a3f17da1e29fe4d8776905a5a1e`)
- **Backports `mac80211`:** `7.2-r5` (`rtw88` 8197G/8197GE + `rtw89` 8852CE/8832BR)
- **Compiler & Toolchain:** `GCC 14.4.0` (`CONFIG_GCC_VERSION="14.4.0"`), `Binutils 2.46`, `musl libc 1.2.6-r5`
- **Package Manager:** `apk-mbedtls 3.0.5-r4` (`CONFIG_SIGNED_PACKAGES=y`, `CONFIG_SIGNATURE_CHECK=y`, signed `packages.adb` = `12,870` B with CI ephemeral ECDSA keypair `private-key.pem` / `public-key.pem`)
- **Pinned Feeds (`feeds.conf.default` / `feeds.buildinfo`):**
  - `packages`: `7f0f2d43acc004846be7208579dec79b4c109ee8`
  - `luci`: `0834d099439e4ba788b4c33c54616d8ee9df5c6e`
  - `routing`: `cc66db23430a923df3fe7941a097c5fd4040087b`
  - `telephony`: `2618106d5846a4a542fdf5809f0d3ed228ce439b`
  - `video`: `094bf58da6682f895255a35a84349a79dab4bf95`
  - `custom-feed` & `luci-theme-proton2025`: **Removed**

---

## 2. Hardening & Feature Verification in `resolved.config`

All key options checked post-`make defconfig` in `ci-reports/resolved.config`:

| Config Symbol | Baseline (`72e80657cd`) | Hardened (`94ce869aa1`) |
|---|---|---|
| `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG` | disabled (`NONE=y`) | **`y`** (`KERNEL_STACKPROTECTOR_STRONG=y`) |
| `CONFIG_KERNEL_KALLSYMS` | disabled | **`y`** |
| `CONFIG_KERNEL_PREEMPT_VOLUNTARY` | disabled | **`y`** |
| `CONFIG_KERNEL_SOFTLOCKUP_DETECTOR` / `PANIC` | disabled | **`y`** / **`y`** |
| `CONFIG_KERNEL_DETECT_HUNG_TASK` | disabled | **`y`** |
| `CONFIG_PKG_CC_STACKPROTECTOR_STRONG` | default (`NONE`) | **`y`** |
| `CONFIG_PKG_FORTIFY_SOURCE_2` | default (`1`) | **`y`** |
| `CONFIG_PKG_RELRO_FULL` | partial | **`y`** |
| `CONFIG_SIGNED_PACKAGES` / `SIGNATURE_CHECK` | default | **`y`** / **`y`** |
| `CONFIG_JSON_CYCLONEDX_SBOM` | disabled | **`y`** |
| `CONFIG_PACKAGE_dnsmasq-full` (`nftset` + `conntrack`) | `dnsmasq` (no `nftset`) | **`y`** (`dnsmasq` disabled) |
| `CONFIG_PACKAGE_luci-theme-openwrt-2020` / `bootstrap` | `bootstrap` (`proton2025` offline) | **`y`** / **`y`** |
| `CONFIG_VERSIONOPT` / `IMAGEOPT` | disabled | **`n`** (see Caveat below) |

**Caveat recorded honestly:** Because `CONFIG_IMAGEOPT=y` was not set alongside `CONFIG_VERSIONOPT=y`, `make defconfig` reset `VERSIONOPT`, so the firmware image uses OpenWrt's default URL (`downloads.openwrt.org/snapshots`, which neither exists for `realtek/rtl8197f` nor matches our signing key) instead of `""`. Crucially, `packages.tdrk.dev` is completely absent, and `index.json` + `packages.adb` (`86` packages) share the hardened `vermagic` `900b89f5acdee095e51c94eedaf30f94`.

---

## 3. Compiled Artifacts, Sizes, Flash Headroom & SHA-256 Checksums

Target `firmware` MTD partition limit (`profiles.json` `file_size_limits.image`): **`16,384,000` bytes** (`16,000 KiB` / `15.625 MiB`).

| Artifact | Baseline Size (`72e80657cd`) | Hardened Size (`94ce869aa1`) | Remaining Flash Space (vs 16,384,000 B) | Hardened SHA-256 |
|---|---|---|---|---|
| `openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin` | 9,633,851 B | **10,944,571 B** (10.44 MiB) | **5,439,429 B** (~5.19 MiB; payload `10,747,963` B) | `de22f547bc51429c8070addc3c9a87c62623ca1e8922aa17aedb3752898344d0` |
| `openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-sysupgrade.bin` | 9,437,459 B | **10,748,177 B** (10.25 MiB) | **5,635,823 B** (~5.37 MiB) | `9a519377c1283c446b9bc766362ae8369bbdabb60139dc69595e3d9fdfab89c3` |
| `openwrt-realtek-rtl8197f-cudy_wr1500-initramfs-kernel.bin` | 8,924,092 B | **10,281,031 B** (9.80 MiB) | N/A (RAM boot) | `545ddadbece7116fccbcfe09ed3c00726c10768fc3ce41f86e8b1fdf40ecf85a` |
| `openwrt-realtek-rtl8197f-cudy_wr1500.bom.cdx.json` (`SBOM.cdx.json`) | N/A | **27,881 B** (`203` components) | — | `b8f60ec67f2b99bfd32a345a6a4f9216e79e9a99be68e4e6ada16f2dd156201b` |
| `openwrt-realtek-rtl8197f-cudy_wr1500.manifest` | 5,544 B (`178` pkgs) | **6,338 B** (**`203`** pkgs) | — | `3230ae7e612691635bfca64fb43f06607fd4605c288a5dcfe2d8e37a7dbd33cc` |

- **Recovery Header Verification (`recovery_install.py`):** Verified `OEM_BOOT` magic at `0x1FC00`, `10,747,963` B `sysupgrade`-compatible payload starting at `0x30000`, `196,608` B recovery prefix + payload checksum matching `sha256sums`.

---

## 4. Compiler Warnings & Build Logs

Inspected all **123** build logs (`logs/**/*.txt`) from run `48257088832`:
- `logs/target/linux/compile.txt` (kernel + `rtl8197f_eth`, `rtl8197f_nat`, `spi-realtek-spic`, `rtl819x_wdt`, `pcie-realtek`, `rtl8367b`): **0 compiler warnings**.
- `logs/package/kernel/mac80211/regular/compile.txt` (`mac80211`, `rtw88`, `rtw89`): **0 compiler warnings**.
- `logs/package/utils/cudy-bdinfo-read/compile.txt`, `luci-app-cpuclk/compile.txt`, `package/libs/libubox/compile.txt`: **0 C compiler warnings** (only standard OpenWrt `ninja: warning: Ignoring jobserver` / `make[5]: warning: jobserver unavailable` messages).
- Remaining upstream userspace logs (`busybox`, `iproute2`, `util-linux`, `linux-atm`) contain only upstream compiler/header redefinition warnings (non-custom code).

---

## 5. Reproducing the Build

```bash
./scripts/feeds update -a && ./scripts/feeds install -a
cp configs/cudy_wr1500_hardened.config .config
make defconfig
make -j$(nproc) BUILD_LOG=1
```

- **Reproducibility status:** Single-pass deterministic OpenWrt build verified in GitHub Actions with pinned feed SHAs and `SOURCE_DATE_EPOCH` tracking (`1796803310` for commit `94ce869aa1`). Exact bit-for-bit two-pass rebuild comparison was not run to conserve CI minutes, and an ephemeral CI APK keypair is generated unless persistent keys are supplied.
