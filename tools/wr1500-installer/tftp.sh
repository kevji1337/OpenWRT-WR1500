#!/bin/sh
# Hardened TFTP installer wrapper for Cudy WR1500 V1.0 (Linux/macOS).
# Usage: ./tftp.sh [router-ip] [extra recovery_install.py options]
DIR=$(cd "$(dirname "$0")" && pwd)

if [ ! -f "$DIR/recovery.bin" ]; then
    echo "recovery.bin not found in $DIR: unpack the full installer archive first." >&2
    exit 1
fi

EXTRA=""
if [ -f "$DIR/sha256sums" ]; then
    EXTRA="--sha256sums $DIR/sha256sums"
fi

for PY in python3 python; do
    if command -v "$PY" >/dev/null 2>&1 &&
       "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 7))' 2>/dev/null; then
        exec "$PY" "$DIR/recovery_install.py" "$DIR/recovery.bin" $EXTRA "$@"
    fi
done

echo "Python 3.7+ is required." >&2
exit 1
