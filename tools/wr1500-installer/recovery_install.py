#!/usr/bin/env python3
"""Hardened TFTP recovery installer for Cudy WR1500 V1.0 (EU).

Self-contained: requires Python 3.7+ standard library only.

Usage:
    python3 recovery_install.py <recovery.bin> [router-ip] --sha256 <hex>
    python3 recovery_install.py <recovery.bin> [router-ip] --sha256sums <file>
    python3 recovery_install.py <recovery.bin> --sha256sums <file> --dry-run

Notes:
  - SHA-256 verification is MANDATORY (via --sha256, --sha256sums, or an adjacent
    sha256sums file in the same directory as the firmware image).
  - --dry-run validates SHA-256, headers, CRC32/16-bit checksums, partition bounds,
    and fwtool metadata completely offline with zero network/socket operations.
  - Physical wiring: plug Ethernet directly into the router's WAN port, assign
    192.168.1.50/24 statically, hold RESET on power-on for >5s until recovery
    mode is active.
  - Completion of TFTP transfer only confirms the bootloader received the image
    into RAM; it does NOT guarantee SPI-NOR flash programming succeeded. Wait until
    the router finishes writing flash and reboots cleanly before touching power.
"""

import argparse
import hashlib
import json
import os
import re
import socket
import struct
import sys
import time
import zlib

DEFAULT_IP = "192.168.1.6"
DEFAULT_PORT = 69
DEFAULT_NAME = "recovery.bin"
TFTP_WRQ, TFTP_DATA, TFTP_ACK, TFTP_ERR = 2, 3, 4, 5
TFTP_BLKSIZE = 512

OEM_BOOT_OFS = 0x1FC00
PAYLOAD_OFS = 0x30000
UIMAGE_MAGIC = b"\x27\x05\x19\x56"
UIMAGE_ARCH_MIPS = 5
CVIMG_OPENWRT_SIG = b"cs6c"
CVIMG_STOCK_SIG = b"cr6c"
WR1500_BURN_ADDR = 0x40000
WR1500_LOAD_ADDR = 0x80A00000
SQUASHFS_MAGIC = b"hsqs"
FWTOOL_MAGIC = b"FWx0"
EXPECTED_DEVICE_IDS = {"cudy,wr1500", "R76"}
FIRMWARE_PART_MAX = 16000 * 1024  # 16,384,000 bytes (0x40000..0xfe0000)


class ImageValidationError(ValueError):
    """Raised when the firmware image fails format, marker, checksum, or SHA-256 checks."""


def compute_sha256(data):
    return hashlib.sha256(data).hexdigest().lower()


def lookup_sha256_in_sums(sums_path, image_path):
    """Find matching SHA-256 entry in a sha256sums file."""
    basename = os.path.basename(image_path)
    entries = []
    with open(sums_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
            if m:
                entries.append((m.group(1).lower(), m.group(2).strip()))

    for digest, fname in entries:
        if os.path.basename(fname) == basename:
            return digest

    if basename == DEFAULT_NAME:
        rec = [d for d, fn in entries if fn.endswith("-squashfs-recovery.bin")]
        if len(rec) == 1:
            return rec[0]

    raise ImageValidationError(
        "No matching SHA-256 entry for %r in %s" % (basename, sums_path)
    )


def parse_fwtool_metadata(data):
    """Parse and validate the trailing FWx0 fwtool metadata block."""
    if len(data) < PAYLOAD_OFS + 16:
        raise ImageValidationError("Image too small for fwtool trailer")
    magic, _crc, _ver_flags, tlen = struct.unpack(">4sIII", data[-16:])
    if magic != FWTOOL_MAGIC:
        raise ImageValidationError(
            "Missing fwtool 'FWx0' trailer required by Cudy recovery bootloader"
        )
    if tlen < 24 or tlen > min(65536, len(data) - PAYLOAD_OFS):
        raise ImageValidationError("Invalid fwtool trailer length: %d" % tlen)

    # OpenWrt fwtool stores an 8-byte signature/header before UTF-8 JSON metadata.
    raw_meta = data[-tlen + 8:-16]
    try:
        meta = json.loads(raw_meta.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ImageValidationError("Invalid fwtool JSON metadata: %s" % exc) from exc

    if not isinstance(meta, dict) or meta.get("metadata_version") != "1.1":
        raise ImageValidationError(
            "Missing or unsupported fwtool metadata_version (expected '1.1')"
        )
    return meta


def verify_profiles_json(profiles_path, actual_sha):
    """Verify device compatibility and recovery SHA-256 in OpenWrt profiles.json if supplied."""
    try:
        with open(profiles_path, "r", encoding="utf-8") as f:
            prof = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise ImageValidationError("Invalid profiles.json (%s): %s" % (profiles_path, exc)) from exc

    cudy = (prof.get("profiles") or {}).get("cudy_wr1500")
    if not isinstance(cudy, dict):
        raise ImageValidationError("profiles.json lacks 'cudy_wr1500' profile")

    supported = set(cudy.get("supported_devices") or [])
    if not EXPECTED_DEVICE_IDS.issubset(supported):
        raise ImageValidationError(
            "profiles.json supported_devices %r does not include %r"
            % (sorted(supported), sorted(EXPECTED_DEVICE_IDS))
        )

    rec_imgs = [img for img in (cudy.get("images") or []) if img.get("type") == "recovery"]
    if not rec_imgs:
        raise ImageValidationError("profiles.json has no 'recovery' image entry")
    if not any((img.get("sha256") or "").lower() == actual_sha for img in rec_imgs):
        raise ImageValidationError(
            "Image SHA-256 %s does not match cudy_wr1500 recovery entry in %s"
            % (actual_sha, profiles_path)
        )


def _verify_uimage_and_cvimg(data, stock_recovery):
    """Validate uImage (0x30000) and Realtek cvimg (0x30040) headers and checksums."""
    hdr = bytearray(data[PAYLOAD_OFS:PAYLOAD_OFS + 64])
    if hdr[:4] != UIMAGE_MAGIC:
        raise ImageValidationError(
            "Missing uImage header (0x27051956) at 0x%x" % PAYLOAD_OFS
        )

    ih_hcrc, _ih_time, ih_size, _ih_load, _ih_ep, ih_dcrc, _os, ih_arch, _type, _comp = (
        struct.unpack(">IIIIIIBBBB", hdr[4:32])
    )
    ih_name = bytes(hdr[32:64]).split(b"\x00", 1)[0]
    if ih_arch != UIMAGE_ARCH_MIPS:
        raise ImageValidationError(
            "Unsupported uImage CPU architecture %d (expected MIPS=%d)" % (ih_arch, UIMAGE_ARCH_MIPS)
        )

    hdr_zero = bytearray(hdr)
    hdr_zero[4:8] = b"\x00\x00\x00\x00"
    calc_hcrc = zlib.crc32(hdr_zero) & 0xFFFFFFFF
    if calc_hcrc != ih_hcrc:
        raise ImageValidationError(
            "uImage header CRC32 mismatch: expected 0x%08x, got 0x%08x" % (ih_hcrc, calc_hcrc)
        )

    data_start = PAYLOAD_OFS + 64
    data_end = data_start + ih_size
    if ih_size < 16 or data_end > len(data):
        raise ImageValidationError("Invalid uImage data size %d" % ih_size)

    calc_dcrc = zlib.crc32(data[data_start:data_end]) & 0xFFFFFFFF
    if calc_dcrc != ih_dcrc:
        raise ImageValidationError(
            "uImage data CRC32 mismatch: expected 0x%08x, got 0x%08x" % (ih_dcrc, calc_dcrc)
        )

    sig, saddr, baddr, flen = struct.unpack(">4sIII", data[data_start:data_start + 16])
    expected_sigs = (CVIMG_STOCK_SIG, CVIMG_OPENWRT_SIG) if stock_recovery else (CVIMG_OPENWRT_SIG,)
    if sig not in expected_sigs:
        raise ImageValidationError(
            "Unexpected Realtek cvimg signature %r at 0x%x (expected %r)"
            % (sig, data_start, expected_sigs)
        )
    if saddr != WR1500_LOAD_ADDR:
        raise ImageValidationError(
            "Unexpected cvimg start address 0x%08x (expected 0x%08x)" % (saddr, WR1500_LOAD_ADDR)
        )
    if baddr != WR1500_BURN_ADDR:
        raise ImageValidationError(
            "Unexpected cvimg burn address 0x%08x (expected 0x%08x)" % (baddr, WR1500_BURN_ADDR)
        )
    if flen != ih_size - 16 or (flen % 2) != 0:
        raise ImageValidationError(
            "Invalid cvimg body length %d (uImage payload=%d)" % (flen, ih_size)
        )

    if sig == CVIMG_OPENWRT_SIG:
        body = data[data_start + 16:data_start + 16 + flen]
        cksum16 = sum(struct.unpack(">%dH" % (flen // 2), body)) & 0xFFFF
        if cksum16 != 0:
            raise ImageValidationError(
                "Realtek cs6c 16-bit checksum failed (0x%04x != 0)" % cksum16
            )

    return ih_name


def validate_recovery_image(
    data,
    expected_sha256=None,
    stock_recovery=False,
    require_sha256=True,
    image_name=None,
    profiles_path=None,
):
    """Strictly verify Cudy WR1500 recovery.bin structure before TFTP upload."""
    if not data:
        raise ImageValidationError("Image is empty")

    actual_sha = compute_sha256(data)
    if require_sha256 and expected_sha256 is None:
        raise ImageValidationError(
            "SHA-256 verification is mandatory: provide --sha256 or --sha256sums"
        )
    if expected_sha256 is not None:
        exp = expected_sha256.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", exp):
            raise ImageValidationError("Invalid expected SHA-256 format: %r" % expected_sha256)
        if actual_sha != exp:
            raise ImageValidationError(
                "SHA-256 mismatch: expected %s, got %s" % (exp, actual_sha)
            )

    if image_name:
        bn = os.path.basename(image_name).lower()
        if "sysupgrade" in bn or "initramfs" in bn or "mid-flash" in bn or "l101" in bn:
            raise ImageValidationError(
                "Refusing non-recovery image filename %r (sysupgrade/initramfs/L101 mid-flash "
                "must NEVER be sent to R76 TFTP recovery)" % os.path.basename(image_name)
            )

    if len(data) <= PAYLOAD_OFS + 80:
        raise ImageValidationError(
            "Image too small (%d bytes); not a valid WR1500 recovery.bin" % len(data)
        )

    # Reject sysupgrade / initramfs / L101 mid-flash images early
    if data[OEM_BOOT_OFS:OEM_BOOT_OFS + 8] != b"OEM_BOOT":
        raise ImageValidationError(
            "Missing OEM_BOOT marker at 0x%x (do NOT send sysupgrade, initramfs, "
            "L101 mid-flash, or stock web-upgrade images to TFTP recovery)" % OEM_BOOT_OFS
        )

    payload_size = len(data) - PAYLOAD_OFS
    if payload_size > FIRMWARE_PART_MAX:
        raise ImageValidationError(
            "Firmware payload too large (%d bytes > %d-byte firmware partition)"
            % (payload_size, FIRMWARE_PART_MAX)
        )

    ih_name = _verify_uimage_and_cvimg(data, stock_recovery=stock_recovery)

    if data.find(SQUASHFS_MAGIC, PAYLOAD_OFS) == -1:
        raise ImageValidationError("Missing SquashFS ('hsqs') filesystem marker")

    meta = parse_fwtool_metadata(data)
    supported = meta.get("supported_devices")
    if supported is not None:
        if not isinstance(supported, list) or not EXPECTED_DEVICE_IDS.intersection(supported):
            raise ImageValidationError(
                "fwtool supported_devices %r does not match Cudy WR1500 V1.0 (%r)"
                % (supported, sorted(EXPECTED_DEVICE_IDS))
            )
    elif stock_recovery and ih_name != b"R76":
        raise ImageValidationError(
            "Stock recovery lacks fwtool supported_devices and uImage name %r != b'R76'" % ih_name
        )

    if stock_recovery and (supported is None or "R76" not in supported):
        raise ImageValidationError(
            "Stock recovery image must identify device 'R76' in fwtool supported_devices"
        )

    # Note: OpenWrt Build/cudy-recovery emits { "metadata_version": "1.1" } intentionally
    # without supported_devices so LuCI sysupgrade rejects recovery.bin. If supported_devices
    # includes OpenWrt board 'cudy_wr1500' version object, ensure this isn't a padded sysupgrade.
    if not stock_recovery and isinstance(meta.get("version"), dict) and meta["version"].get("board") == "cudy_wr1500":
        raise ImageValidationError(
            "fwtool trailer matches a sysupgrade image rather than cudy-recovery minimal trailer"
        )

    if profiles_path:
        verify_profiles_json(profiles_path, actual_sha)

    return actual_sha


def check_local_interface(router_ip, port=DEFAULT_PORT, require_same_subnet=True):
    """Verify routing path to router_ip uses the expected /24 subnet."""
    resolved_ip = socket.gethostbyname(router_ip)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((resolved_ip, port))
        local_ip = s.getsockname()[0]
    except OSError as e:
        raise RuntimeError("No route to %s: %s" % (resolved_ip, e))
    finally:
        s.close()

    net = resolved_ip.rsplit(".", 1)[0] + "."
    if not local_ip.startswith(net):
        msg = (
            "Route to %s uses local IP %s (not in %sx/24). "
            "Configure e.g. %s50/24 on the Ethernet adapter wired to the WAN port "
            "and disconnect Wi-Fi/conflicting networks." % (resolved_ip, local_ip, net, net)
        )
        if require_same_subnet:
            raise RuntimeError(msg)
        print("WARNING: %s" % msg)
    else:
        print("Local interface address: %s (expected subnet %s0/24)" % (local_ip, net))
    return resolved_ip, local_ip


def _recv_matching_ack(sock, expected_blk, expected_ip, expected_port=None):
    """Receive next valid ACK without resending DATA on stale duplicate ACKs."""
    deadline = time.monotonic() + sock.gettimeout()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout("timed out waiting for ACK %d" % expected_blk)
        sock.settimeout(remaining)
        pkt, addr = sock.recvfrom(1024)
        if addr[0] != expected_ip:
            continue
        if expected_port is not None and addr[1] != expected_port:
            continue
        if len(pkt) < 4:
            continue
        op, blk = struct.unpack("!HH", pkt[:4])
        if op == TFTP_ERR:
            err_code = blk
            err_msg = pkt[4:].split(b"\0", 1)[0].decode("utf-8", errors="replace")
            raise RuntimeError("TFTP error (%d) at block %d: %s" % (err_code, expected_blk, err_msg))
        if op == TFTP_ACK:
            if blk == (expected_blk & 0xFFFF):
                return addr
            # Duplicate/stale ACK for an earlier block: drain without triggering resend
            continue


def tftp_put(data, host, filename, port=DEFAULT_PORT, timeout=2.0, retries=8, quiet=False):
    """Write-only RFC 1350/1123 TFTP client (octet, 512-byte blocks). Returns bytes sent."""
    target_ip = socket.gethostbyname(host)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        wrq = struct.pack("!H", TFTP_WRQ) + filename.encode("ascii") + b"\0octet\0"
        peer = None
        for _ in range(retries):
            sock.sendto(wrq, (target_ip, port))
            sock.settimeout(timeout)
            try:
                peer = _recv_matching_ack(sock, 0, target_ip, expected_port=None)
                break
            except (socket.timeout, ConnectionResetError):
                time.sleep(0.2)
                continue
        else:
            raise RuntimeError(
                "No valid ACK(0) from %s:%d. Verify:\n"
                "  - the router is in recovery mode (LED blue+red for >5 s),\n"
                "  - Ethernet cable is plugged into the router's WAN port,\n"
                "  - host adapter has static 192.168.1.x/24 IP and firewall allows UDP.\n"
                % (target_ip, port)
            )

        block = 1
        off = 0
        t0 = time.monotonic()
        while True:
            chunk = data[off:off + TFTP_BLKSIZE]
            pkt = struct.pack("!HH", TFTP_DATA, block & 0xFFFF) + chunk
            for _ in range(retries):
                sock.sendto(pkt, peer)
                sock.settimeout(timeout)
                try:
                    _recv_matching_ack(sock, block, target_ip, expected_port=peer[1])
                    break
                except (socket.timeout, ConnectionResetError):
                    continue
            else:
                raise RuntimeError("TFTP block %d not acknowledged after %d retries" % (block, retries))

            off += len(chunk)
            if not quiet and (block % 256 == 0 or len(chunk) < TFTP_BLKSIZE):
                rate = off / max(time.monotonic() - t0, 1e-3) / 1024
                pct = off * 100 // len(data) if data else 100
                sys.stdout.write("\r  %d/%d bytes (%d%%) %.0f KiB/s " % (off, len(data), pct, rate))
                sys.stdout.flush()

            if len(chunk) < TFTP_BLKSIZE:
                if not quiet:
                    print()
                return off
            block += 1
    finally:
        sock.close()


def _resolve_expected_sha(args):
    if args.sha256:
        return args.sha256
    sums_path = args.sha256sums
    if not sums_path:
        candidate = os.path.join(os.path.dirname(os.path.abspath(args.image)), "sha256sums")
        if os.path.isfile(candidate):
            sums_path = candidate
    if sums_path:
        return lookup_sha256_in_sums(sums_path, args.image)
    raise ImageValidationError(
        "SHA-256 verification is mandatory: specify --sha256 <hex>, --sha256sums <file>, "
        "or place a sha256sums file alongside the firmware image."
    )


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("image", help="recovery firmware image (*-squashfs-recovery.bin or stock R76 flash.bin)")
    p.add_argument("router_ip", nargs="?", default=DEFAULT_IP, help="bootloader IP (default %s)" % DEFAULT_IP)
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="TFTP UDP port (default %d)" % DEFAULT_PORT)
    p.add_argument("--name", default=DEFAULT_NAME, help="remote filename in WRQ (default %s)" % DEFAULT_NAME)
    p.add_argument("--sha256", help="expected SHA-256 hex digest of image (required unless --sha256sums)")
    p.add_argument("--sha256sums", help="path to release sha256sums file to verify against")
    p.add_argument("--profiles", help="optional OpenWrt profiles.json path for extra cudy_wr1500 device check")
    p.add_argument("--stock-recovery", action="store_true",
                   help="validate as Cudy R76 OEM stock recovery image (OEM_BOOT + cr6c/cs6c + R76)")
    p.add_argument("--dry-run", action="store_true",
                   help="validate image offline without touching network interfaces or sending TFTP packets")
    p.add_argument("--allow-routed", action="store_true",
                   help="warn instead of aborting if route to router_ip is outside its /24 subnet")
    p.add_argument("--timeout", type=float, default=2.0, help="per-packet timeout in seconds")
    p.add_argument("--retries", type=int, default=8, help="retries per packet")
    args = p.parse_args(argv)

    if not os.path.isfile(args.image):
        sys.exit("ERROR: No such file: %s" % args.image)

    with open(args.image, "rb") as f:
        img = f.read()

    try:
        expected_sha = _resolve_expected_sha(args)
    except (OSError, ImageValidationError) as e:
        sys.exit("ERROR: %s" % e)

    profiles_path = args.profiles
    if not profiles_path and not args.stock_recovery:
        adj_profiles = os.path.join(os.path.dirname(os.path.abspath(args.image)), "profiles.json")
        if os.path.isfile(adj_profiles):
            profiles_path = adj_profiles

    try:
        actual_sha = validate_recovery_image(
            img,
            expected_sha256=expected_sha,
            stock_recovery=args.stock_recovery,
            require_sha256=True,
            image_name=args.image,
            profiles_path=profiles_path,
        )
    except ImageValidationError as e:
        sys.exit("ERROR: Incompatible image: %s" % e)

    print("Image verified: %s (%d bytes, payload %d bytes)" % (args.image, len(img), len(img) - PAYLOAD_OFS))
    print("SHA-256: %s" % actual_sha)

    if args.dry_run:
        print("DRY-RUN OK: validation passed offline; zero network operations performed.")
        return 0

    try:
        target_ip, _ = check_local_interface(
            args.router_ip, port=args.port, require_same_subnet=not args.allow_routed
        )
    except RuntimeError as e:
        sys.exit("ERROR: %s" % e)

    print("TFTP put -> %s:%d (%s)" % (target_ip, args.port, args.name))
    try:
        sent = tftp_put(
            img, target_ip, args.name, port=args.port, timeout=args.timeout, retries=args.retries
        )
    except (RuntimeError, OSError) as e:
        sys.exit("\nERROR: %s" % e)
    except KeyboardInterrupt:
        sys.exit("\nInterrupted")

    print("Transferred %d bytes to bootloader RAM at %s." % (sent, target_ip))
    print(
        "\nIMPORTANT: TFTP upload completion does NOT guarantee flash write completed.\n"
        "Do NOT power off the router. Wait several minutes until it finishes writing flash,\n"
        "reboots automatically, and shows a solid blue LED. Then set your PC back to DHCP,\n"
        "move the Ethernet cable from WAN to a LAN port (lan1..lan3), and open https://192.168.1.1."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
