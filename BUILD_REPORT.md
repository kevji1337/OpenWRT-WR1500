# Firmware Build Report — Cudy WR1500 V1.0 (`7420e785b8`)

- **Repository:** `https://github.com/kevji1337/OpenWRT-WR1500`
- **Branch:** `audit/firmware-hardening`
- **Workflow:** [`.github/workflows/build-wr1500-audit.yml`](.github/workflows/build-wr1500-audit.yml)
- **Phase 3 Build Commit:** `7420e785b8290438196fe30bc8172f0c87be8790` (`r36722-7420e785b8`)
- **CI Run (All 4 Jobs GREEN):** [`48572943216`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48572943216) — **SUCCESS**
  - `Static Analysis, Patch Checks & Installer Tests` (`ID 149245643472`): **55s**
  - `Linux Netns WireGuard Kill Switch & Leak Suite` (`ID 149245643927`): **2m 16s** (`29/29 PASSED`)
  - `Build Firmware (repro-pass-1)` (`ID 149247352334`): **55m 37s** (AWS host `ip-10-0-133-181`, `7.0.0-1018-aws`)
  - `Build Firmware (repro-pass-2)` (`ID 149247352376`): **1h 1m 52s** (Azure host `runnervmdxvd2`, `7.0.0-1020-azure`)
- **Upstream Baseline Reference:** [`48170062406`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48170062406) (`72e80657cd92c0a98a6c2664ac4745ff433b054f` — **SUCCESS**, `1h 19m 35s`)
- **Optimized Single-Pass + ImageBuilder CI Verification:** [`48591428913`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48591428913) (`793f75bbe9` — **SUCCESS**: Static `55s`, Netns `1m 52s`, `Build Firmware (repro-pass-1)` **`29m 08s`** total with `tools/install` & `toolchain/install` skipped via warm stamp cache and `12m 56s` firmware + standalone ImageBuilder build; local build script added at [`scripts/build-local.sh`](scripts/build-local.sh))

---

## 1. Toolchain, Kernel, and Pinned Feeds

Verified verbatim from [`audit/phase3-artifacts/build_env.txt`](audit/phase3-artifacts/build_env.txt), [`audit/phase3-artifacts/profiles.json`](audit/phase3-artifacts/profiles.json), [`audit/phase3-artifacts/feeds.buildinfo`](audit/phase3-artifacts/feeds.buildinfo), and [`resolved.config`](resolved.config):

- **Target / Architecture:** `realtek/rtl8197f`, `mipsel_24kc`, profile `cudy_wr1500` (`["cudy,wr1500", "R76"]`)
- **Linux Kernel:** `6.18.52-r1` (`vermagic`: **`a7ec18b5a4fa9cd5438b46fc14848c22`** — identical in Pass 1 & Pass 2)
- **Backports `mac80211`:** `7.2-r5` (`rtw88` 8197G/8197GE + `rtw89` 8852CE/8832BR)
- **Compiler & Toolchain:** `GCC 14.4.0` (`CONFIG_GCC_VERSION="14.4.0"`), `Binutils 2.46.1` (`CONFIG_BINUTILS_VERSION="2.46.1"`), `musl libc 1.2.6-r5`
- **Optimization & ABI Flags:** `-Os -pipe -mno-branch-likely -mips32r2 -mtune=24kc`, `CONFIG_SOFT_FLOAT=y`, `CONFIG_CPU_TYPE="24kc"`
- **Package Manager:** `apk-mbedtls 3.0.5-r4`, `CONFIG_USE_APK=y`, `CONFIG_SIGNATURE_CHECK=y`, `CONFIG_SIGNED_PACKAGES=y`
- **Pinned Feeds:**
  - `packages`: `7f0f2d43acc004846be7208579dec79b4c109ee8`
  - `luci`: `0834d099439e4ba788b4c33c54616d8ee9df5c6e`
  - `routing`: `cc66db23430a923df3fe7941a097c5fd4040087b`
  - `telephony`: `2618106d5846a4a542fdf5809f0d3ed228ce439b`
  - `video`: `094bf58da6682f895255a835a84349a79dab4bf95`

---

## 2. Hardening & Feature Verification in `resolved.config` and Compiler Logs

Verified directly post-`make defconfig` in [`resolved.config`](resolved.config) (`278,225` B, SHA-256 `5433bd76e1e41e32c95e0532369b2162be0739b1e3a18b44b7a28ea0d286508b`) and compile logs:

| Option / Mitigation | Resolved Value | Verified Evidence |
|---|---|---|
| `CONFIG_KERNEL_STACKPROTECTOR_STRONG` | `y` | `resolved.config` |
| `CONFIG_KERNEL_KALLSYMS` | `y` | `resolved.config` (enabled for hardware bench diagnostics) |
| `CONFIG_KERNEL_PREEMPT_VOLUNTARY` | `y` | `resolved.config` |
| `CONFIG_PKG_CC_STACKPROTECTOR_STRONG` | `y` | `dnsmasq`/`dropbear` logs show `-fstack-protector-strong` |
| `CONFIG_PKG_FORTIFY_SOURCE_2` | `y` | Compile logs show `-D_FORTIFY_SOURCE=2` |
| `CONFIG_PKG_RELRO_FULL` | `y` | Linker flags `-Wl,-z,now -Wl,-z,relro` / `-znow -zrelro` |
| `CONFIG_PKG_ASLR_PIE_REGULAR` | `y` | `-specs=.../hardened-ld-pie.specs` on network daemons |
| `CONFIG_IMAGEOPT` + `CONFIG_VERSIONOPT` | `y` + `y` | Fixed Phase 2 reset; `version.buildinfo = r36722-7420e785b8` |
| `CONFIG_USE_APK` + `CONFIG_SIGNATURE_CHECK` | `y` + `y` | Signed `packages.adb` (`12,013` B in Pass 1) |
| `CONFIG_PACKAGE_dnsmasq-full` | `y` | `logs_dnsmasq_full_compile.txt`: `-DHAVE_NFTSET -DHAVE_CONNTRACK -DHAVE_DNSSEC` |
| `CONFIG_PACKAGE_smartdns` / `pbr` | not built | Replaced by `wr1500-vpn 1.0.0-r1` + `luci-app-wr1500-vpn` (`189` manifest pkgs) |

---

## 3. Compiled Artifacts, Sizes, Flash Headroom & SHA-256 Checksums

MTD `firmware` partition limit (`profiles.json` `file_size_limits.image`, `dts` `0x40000`–`0xfe0000`): **`16,384,000` bytes** (`15.625 MiB`).

| Artifact (`repro-pass-1`, CI `48572943216`) | Size | Remaining `firmware` / Overlay Headroom | SHA-256 (`sha256sums`) |
|---|---|---|---|
| `openwrt-wr1500-hardened-snapshot-r36722-7420e785b8-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin` | **9,371,707 B** (8.94 MiB) | **7,208,901 B** (~6.87 MiB; payload `9,175,099` B written at `0x40000`) | `69760db68c25c12809cf882ebfaf90f70749223e5b0e4126a9fbb1073e2a6c6c` |
| `openwrt-wr1500-hardened-snapshot-r36722-7420e785b8-realtek-rtl8197f-cudy_wr1500-squashfs-sysupgrade.bin` | **9,175,329 B** (8.75 MiB) | **7,208,671 B** (~6.87 MiB) | `cfe85d8f304ed6fc4a65361f0071bae953aede99b3aeb7e0120af72089fb31fe` |
| `openwrt-wr1500-hardened-snapshot-r36722-7420e785b8-realtek-rtl8197f-cudy_wr1500-initramfs-kernel.bin` | **8,826,456 B** (8.42 MiB) | N/A (RAM boot) | `ef0468b739b1ee35c40affe82f375fb535951fac01b3f6b807fb33dc7725828b` |
| `openwrt-wr1500-hardened-snapshot-r36722-7420e785b8-realtek-rtl8197f-cudy_wr1500.bom.cdx.json` (`SBOM.cdx.json`) | **25,937 B** | Verbatim in repo root | `d6827bdb58d501d6c001062e39250291cd76704fabcf2469b6918fe63fdc4a98` |
| `openwrt-wr1500-hardened-snapshot-r36722-7420e785b8-realtek-rtl8197f-cudy_wr1500.manifest` | **5,977 B** (`189` pkgs) | Verbatim in repo root | `6878936f70f5964b7093ee10a9cebc5ca16009bca3f9e8eac39069123f61e862` |

Compared to Phase 2 (`10,944,571` B recovery / `203` packages), removing unused heavy components (`smartdns`, upstream `pbr`, `curl`/`openssl` chain) reduced the flash image by **~1.50 MiB** and expanded writable JFFS2 overlay headroom to **~6.87 MiB** (well over 40% free space inside the `16,384,000` B `firmware` partition).

---

## 4. Compiler Warnings & Patch Verification (`48572943216`)

- `audit/phase3-artifacts/linux-prepare.log` & `mac80211-prepare.log`: all patches applied cleanly without fuzz failure.
- `audit/phase3-artifacts/logs_target_linux_compile.txt`: **0 warnings, 0 errors**.
- `logs/package/network/config/wr1500-vpn/compile.txt` & `logs/package/utils/luci-app-wr1500-vpn/compile.txt`: **0 warnings, 0 errors**.
- `audit/phase3-artifacts/logs_target_linux_install.txt`: only standard upstream Linux 6.18 `modpost: missing MODULE_DESCRIPTION()` notices on loadable modules.
- `audit/phase3-artifacts/compiler_warnings.txt` (`1000`-line captured slice): only upstream userspace diagnostics (`dropbear` unused/pedantic notices, `linux-atm`/`iptables` musl vs UAPI macro redefinition warnings `_IOC`/`_IO`/`NGROUPS_MAX`).
