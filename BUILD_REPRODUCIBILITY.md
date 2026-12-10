# Build Reproducibility & Two-Pass Comparison Report (`7420e785b8`)

- **CI Run:** [`48572943216`](https://github.com/kevji1337/OpenWRT-WR1500/actions/runs/48572943216)
- **Commit:** `7420e785b8290438196fe30bc8172f0c87be8790`
- **Pinned `SOURCE_DATE_EPOCH`:** `1796914286` (Git commit Unix timestamp -> uImage `ih_time = 0x6b1abc6e`)

---

## 1. Execution Environments (Pass 1 vs Pass 2)

From [`audit/phase3-artifacts/build_env.txt`](audit/phase3-artifacts/build_env.txt) and [`audit/phase3-artifacts/pass2_build_env.txt`](audit/phase3-artifacts/pass2_build_env.txt):

| Parameter | `repro-pass-1` (`149247352334`) | `repro-pass-2` (`149247352376`) |
|---|---|---|
| Runner VM & Host Kernel | AWS `ip-10-0-133-181` (`7.0.0-1018-aws`) | Azure `runnervmdxvd2` (`7.0.0-1020-azure`) |
| Host GCC | `13.3.0-6ubuntu2~24.04.1` | `13.3.0-6ubuntu2~24.04.1` |
| `GIT_COMMIT` / `SOURCE_DATE_EPOCH` | `7420e785b8...` / `1796914286` | `7420e785b8...` / `1796914286` |
| Signing Strategy | `ephemeral_per_build` | `ephemeral_per_build` |
| OpenWrt `vermagic` | `a7ec18b5a4fa9cd5438b46fc14848c22` | `a7ec18b5a4fa9cd5438b46fc14848c22` |

---

## 2. Metadata & SBOM Determinism (100% Bit-Identical)

| File | Pass 1 Size / SHA-256 | Pass 2 Size / SHA-256 | Bit-Identical? |
|---|---|---|---|
| `config.buildinfo` | `3,625` B / `7800829c680e484b1cf3ad93157862ba35bc06a24b51f99b7ee585d1be6b82ec` | Same | **YES** |
| `feeds.buildinfo` | `487` B / `c3522b56fc795eb429f72926b575079c0b5a76b149cd50f704b0241f5e6ff684` | Same | **YES** |
| `version.buildinfo` | `18` B / `8d728580e3ae41b35c3c4e0f213b2f29bed36359e5587699cc681be6beb1226a` | Same | **YES** |
| `resolved.config` | `278,225` B / `5433bd76e1e41e32c95e0532369b2162be0739b1e3a18b44b7a28ea0d286508b` | Same | **YES** |
| `...cudy_wr1500.manifest` | `5,977` B / `6878936f70f5964b7093ee10a9cebc5ca16009bca3f9e8eac39069123f61e862` | Same | **YES** |
| `...cudy_wr1500.bom.cdx.json` | `25,937` B / `d6827bdb58d501d6c001062e39250291cd76704fabcf2469b6918fe63fdc4a98` | Same | **YES** |
| `Packages.bom.cdx.json` | `20,928` B / `66dde41a13c4864d649802541e5da3e60309206ec55281465a969a43a6af012b` | Same | **YES** |
| `packages/index.json` | `3,054` B / `ad243fe58998e54e8eb4690ca4d317e421fa4be388c17aa6b1db20c5e46bcbde` | Same | **YES** |

---

## 3. Binary Images Comparison (Honest Verdict: NOT Bit-for-Bit Identical)

| Binary Artifact | Pass 1 Size & SHA-256 | Pass 2 Size & SHA-256 | Structural Diff Analysis |
|---|---|---|---|
| `squashfs-recovery.bin` | `9,371,707` B (`69760db68c25c128...`) | `9,371,707` B (`3ceadc37536ca4ab...`) | Identical `9,371,707` B total length, identical `0x00000–0x2ffff` `rt-loader` (`OEM_BOOT` untouched), identical `hsqs` offset (`0x320000`), identical `FWx0` trailer offset (`0x8f002b`). Differs starting at `0x30004` (`uImage` `ih_hcrc`, compressed kernel `3,074,780` vs `3,074,844` B = `+64` B) and inside SquashFS `rootfs`. |
| `squashfs-sysupgrade.bin` | `9,175,329` B (`cfe85d8f304ed6fc...`) | `9,175,329` B (`851f5eda286a592b...`) | Identical `9,175,329` B length, `hsqs` offset `0x2f0000`, `FWx0` offset `0x8c0111`. Same `64` B uImage + rootfs delta. |
| `initramfs-kernel.bin` | `8,826,456` B (`ef0468b739b1ee35...`) | `8,827,308` B (`31a8b22e18dae4f3...`) | `+852` B difference due to embedded `initramfs` cpio + kernel compression delta (`first_diff_off: 0x78`). |
| `packages/packages.adb` | `12,013` B (`ebd0e3e5007cd298...`) | `12,019` B (`ce00b9b441f11128...`) | Signed dynamically with per-build ephemeral ECDSA keypair (`signing_strategy.txt`). |

### Root Causes of Non-Bit-Identical Payloads

1. **Per-Build Ephemeral APK Signing Keys (`ephemeral_per_build`):** Pass 1 and Pass 2 generate distinct `private-key.pem` / `public-key.pem` pairs, changing `/etc/apk/keys/*` inside the SquashFS/`initramfs` filesystem and APK database signatures (`packages.adb`). Using a persistent repository key via `WR1500_APK_PRIVATE_KEY_PEM` removes the rootfs key delta.
2. **Compressed Linux Kernel Payload (`3,074,780` vs `3,074,844` B):** Even with identical `SOURCE_DATE_EPOCH=1796914286`, `KERNEL_BUILD_USER=""`, and `KERNEL_BUILD_DOMAIN=""`, the compressed `vmlinux` stream differed by `64` bytes between independent hosts (`ip-10-0-133-181` vs `runnervmdxvd2`), likely from embedded build host/compiler parallelism or kernel build metadata not stripped by OpenWrt's default `target/linux` rules.
3. **Verdict:** Configuration, feeds, ABI (`vermagic`), `SOURCE_DATE_EPOCH`, image layout offsets, total image sizes (`9,371,707` B / `9,175,329` B), and SBOM/manifest are **100% deterministic**, while final `.bin` checksums are **NOT bit-for-bit identical** across clean runs. Bit-for-bit reproducibility is explicitly **not claimed**.

---

## 4. Explanation of the Phase 2 SBOM SHA-256 Discrepancy

Independent review of Phase 2 noted a SHA-256 mismatch for `SBOM.cdx.json`:
- Phase 2 `BUILD_REPORT.md` reported: `b8f60ec67f2b99bfd32a345a6a4f9216e79e9a99be68e4e6ada16f2dd156201b` (`27,881` bytes).
- Committed `SBOM.cdx.json` at commit `0038ed8be5` had: `0fdc3a63ed3b648112d95ad9846524386b669d7049765294b92604f7190a3648` (`50,050` bytes).

**Verified Cause:** During Phase 2 handoff assembly, OpenWrt's compact raw CycloneDX JSON output (`27,881` bytes, `b8f60ec6...`) was pretty-printed (`json.dumps(..., indent=2)`) when copied into git (`50,050` bytes, `0fdc3a63...`), changing whitespace/hashes without altering logical fields.

**Phase 3 Remediation:** [`SBOM.cdx.json`](SBOM.cdx.json) is committed **byte-for-byte verbatim** (`shutil.copy2` without parsing or reformatting) directly from CI run `48572943216` (`25,937` bytes, SHA-256 `d6827bdb58d501d6c001062e39250291cd76704fabcf2469b6918fe63fdc4a98`), matching both Pass 1 and Pass 2 `ci-reports/sha256sums`.
