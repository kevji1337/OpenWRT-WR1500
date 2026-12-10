#!/usr/bin/env bash
set -euo pipefail

# Local reproducible/hardened build helper for Cudy WR1500 V1.0 EU
# Supports native Linux/WSL2 hosts or isolated Ubuntu 24.04 Docker container.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
JOBS="$(nproc 2>/dev/null || echo 4)"
CLEAN=0
ENABLE_IB=0
USE_DOCKER=0
IMAGE_ONLY=0

usage() {
  cat <<'EOF'
Usage: scripts/build-local.sh [options]

Options:
  -j, --jobs N        Parallel make jobs (default: nproc)
  --clean             Run clean/dirclean before building
  --imagebuilder      Enable CONFIG_IB=y + CONFIG_IB_STANDALONE=y
  --docker            Run the build inside a clean ubuntu:24.04 Docker container
  --dry-run-only      Skip compilation and validate existing build output only
  -h, --help          Show this help
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    -j|--jobs)
      JOBS="${2:?Missing job count}"
      shift 2
      ;;
    --clean) CLEAN=1; shift ;;
    --imagebuilder) ENABLE_IB=1; shift ;;
    --docker) USE_DOCKER=1; shift ;;
    --dry-run-only) IMAGE_ONLY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ "$USE_DOCKER" -eq 1 ]; then
  command -v docker >/dev/null 2>&1 || { echo "ERROR: docker not found in PATH" >&2; exit 1; }
  EXTRA_FLAGS=""
  [ "$CLEAN" -eq 1 ] && EXTRA_FLAGS="$EXTRA_FLAGS --clean"
  [ "$ENABLE_IB" -eq 1 ] && EXTRA_FLAGS="$EXTRA_FLAGS --imagebuilder"
  [ "$IMAGE_ONLY" -eq 1 ] && EXTRA_FLAGS="$EXTRA_FLAGS --dry-run-only"
  exec docker run --rm -it \
    -v "$ROOT_DIR:/work" \
    -w /work \
    -e DEBIAN_FRONTEND=noninteractive \
    -e "BUILD_JOBS=$JOBS" \
    -e "BUILD_EXTRA_FLAGS=$EXTRA_FLAGS" \
    ubuntu:24.04 bash -lc '
      set -euo pipefail
      apt-get update
      apt-get install -y build-essential clang flex bison g++ gawk gcc-multilib g++-multilib gettext git libncurses-dev libssl-dev python3 python3-setuptools python3-pyelftools rsync swig unzip zlib1g-dev file wget qemu-utils ccache
      useradd -m -s /bin/bash builder || true
      chown -R builder:builder /work
      su - builder -c "cd /work && bash scripts/build-local.sh -j $BUILD_JOBS $BUILD_EXTRA_FLAGS"
    '
fi

if [ "$(id -u)" -eq 0 ]; then
  echo "ERROR: OpenWrt refuses to build as root unless FORCE_UNSAFE_CONFIGURE=1 (use a normal Linux/WSL2 user or --docker)." >&2
  exit 1
fi

cd "$ROOT_DIR"

if [ "$IMAGE_ONLY" -eq 0 ]; then
  for tool in gcc g++ make python3 git rsync gawk unzip file; do
    command -v "$tool" >/dev/null 2>&1 || { echo "ERROR: Missing required host tool: $tool" >&2; exit 1; }
  done

  if [ "$CLEAN" -eq 1 ]; then
    make dirclean
  fi

  ./scripts/feeds update -a
  ./scripts/feeds install -a
  cp configs/cudy_wr1500_hardened.config .config
  if [ "$ENABLE_IB" -eq 1 ]; then
    {
      echo "CONFIG_IB=y"
      echo "CONFIG_IB_STANDALONE=y"
    } >> .config
  fi
  if command -v ccache >/dev/null 2>&1; then
    echo "CONFIG_CCACHE=y" >> .config
    export CCACHE_DIR="${CCACHE_DIR:-$ROOT_DIR/.ccache}"
    mkdir -p "$CCACHE_DIR"
  fi
  make defconfig

  for sym in \
    CONFIG_IMAGEOPT=y \
    CONFIG_VERSIONOPT=y \
    CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y \
    CONFIG_KERNEL_KALLSYMS=y \
    CONFIG_PKG_ASLR_PIE_REGULAR=y \
    CONFIG_PKG_CC_STACKPROTECTOR_STRONG=y \
    CONFIG_PKG_FORTIFY_SOURCE_2=y \
    CONFIG_PKG_RELRO_FULL=y \
    CONFIG_SIGNED_PACKAGES=y \
    CONFIG_SIGNATURE_CHECK=y \
    CONFIG_JSON_CYCLONEDX_SBOM=y \
    CONFIG_PACKAGE_dnsmasq-full=y \
    CONFIG_PACKAGE_dnsmasq_full_nftset=y \
    CONFIG_PACKAGE_wr1500-vpn=y \
    CONFIG_PACKAGE_luci-app-wr1500-vpn=y; do
    grep -qx "$sym" .config || { echo "ERROR: Missing hardened config symbol after defconfig: $sym" >&2; exit 1; }
  done
  grep -qx 'CONFIG_VERSION_REPO="file:///etc/apk/local-repo"' .config

  make -j"$JOBS" download
  mkdir -p build_logs
  set -o pipefail
  make -j"$JOBS" BUILD_LOG=1 2>&1 | tee build_logs/local-build.log
fi

OUT="bin/targets/realtek/rtl8197f"
REC="$(ls "$OUT"/*cudy_wr1500-squashfs-recovery.bin | head -n 1)"
SYS="$(ls "$OUT"/*cudy_wr1500-squashfs-sysupgrade.bin | head -n 1)"
[ -s "$REC" ] && [ -s "$SYS" ]

python3 -B tools/wr1500-installer/recovery_install.py "$REC" \
  --sha256sums "$OUT/sha256sums" \
  --profiles "$OUT/profiles.json" \
  --dry-run

echo "Build and validation succeeded:"
ls -lh "$REC" "$SYS"
