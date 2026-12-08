#!/usr/bin/env python3
"""Hardened TFTP recovery installer for Cudy WR1500 V1.0 (EU).

Self-contained: requires Python 3.7+ standard library only.

Usage:
    python3 recovery_install.py <recovery.bin> [router-ip] [--sha256 <hex> | --sha256sums <file>]

Requirements for physical recovery:
  - Connect the computer directly to the router's WAN port with an Ethernet cable.
  - Configure a static IPv4 address on that interface in the router's recovery subnet
    (e.g. 192.168.1.50/24) and disable Wi-Fi / other interfaces using 192.168.1.x.
  - Hold RESET while powering on until the LED stays blue+red for >5 seconds.
  - Note: Completion of TFTP transfer only confirms the bootloader received the image
    in RAM; it does NOT guarantee flash programming has finished. Wait until the router
    reboots and shows a solid blue LED before removing power.
"""

import argparse
import hashlib
import os
import re
import socket
import struct
import sys
import time

DEFAULT_IP = "192.168.1.6"
DEFAULT_PORT = 69
DEFAULT_NAME = "recovery.bin"
TFTP_WRQ, TFTP_DATA, TFTP_ACK, TFTP_ERR = 2, 3, 4, 5
TFTP_BLKSIZE = 512

OEM_BOOT_OFS = 0x1FC00
PAYLOAD_OFS = 0x30000
UIMAGE_MAGIC = b"\x27\x05\x19\x56"
CVIMG_SIG = b"cs6c"
SQUASHFS_MAGIC = b"hsqs"
FIRMWARE_PART_MAX = 16000 * 1024  # 16,384,000 bytes (0x40000..0xfe0000)


class ImageValidationError(ValueError):
    """Raised when the firmware image fails format, marker, size, or SHA-256 checks."""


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


def validate_recovery_image(data, expected_sha256=None, stock_recovery=False):
    """Strictly verify Cudy WR1500 recovery.bin structure before TFTP upload."""
    if not data:
        raise ImageValidationError("Image is empty")

    actual_sha = compute_sha256(data)
    if expected_sha256 is not None:
        exp = expected_sha256.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", exp):
            raise ImageValidationError("Invalid expected SHA-256 format: %r" % expected_sha256)
        if actual_sha != exp:
            raise ImageValidationError(
                "SHA-256 mismatch: expected %s, got %s" % (exp, actual_sha)
            )

    if len(data) <= PAYLOAD_OFS + 64:
        raise ImageValidationError(
            "Image too small (%d bytes); not a valid WR1500 recovery.bin" % len(data)
        )

    # Reject sysupgrade / initramfs images early
    if data[OEM_BOOT_OFS:OEM_BOOT_OFS + 8] != b"OEM_BOOT":
        raise ImageValidationError(
            "Missing OEM_BOOT marker at 0x%x (do NOT send sysupgrade, initramfs, "
            "or stock web-upgrade images to TFTP recovery)" % OEM_BOOT_OFS
        )

    payload_size = len(data) - PAYLOAD_OFS
    if payload_size > FIRMWARE_PART_MAX:
        raise ImageValidationError(
            "Firmware payload too large (%d bytes > %d-byte firmware partition)"
            % (payload_size, FIRMWARE_PART_MAX)
        )

    if not stock_recovery:
        if data[PAYLOAD_OFS:PAYLOAD_OFS + 4] != UIMAGE_MAGIC:
            raise ImageValidationError(
                "Missing uImage header (0x27051956) at 0x%x; expected OpenWrt recovery.bin"
                % PAYLOAD_OFS
            )
        if data[PAYLOAD_OFS + 64:PAYLOAD_OFS + 68] != CVIMG_SIG:
            raise ImageValidationError(
                "Missing Realtek cs6c header at 0x%x" % (PAYLOAD_OFS + 64)
            )
        if data.find(SQUASHFS_MAGIC, PAYLOAD_OFS) == -1:
            raise ImageValidationError("Missing SquashFS ('hsqs') filesystem marker")
        if b'"metadata_version"' not in data[-512:]:
            raise ImageValidationError(
                "Missing fwtool 'metadata_version' trailer required by Cudy recovery bootloader"
            )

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


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("image", help="recovery firmware image (*-squashfs-recovery.bin)")
    p.add_argument("router_ip", nargs="?", default=DEFAULT_IP, help="bootloader IP (default %s)" % DEFAULT_IP)
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="TFTP UDP port (default %d)" % DEFAULT_PORT)
    p.add_argument("--name", default=DEFAULT_NAME, help="remote filename in WRQ (default %s)" % DEFAULT_NAME)
    p.add_argument("--sha256", help="expected SHA-256 hex digest of image")
    p.add_argument("--sha256sums", help="path to release sha256sums file to verify against")
    p.add_argument("--stock-recovery", action="store_true",
                   help="validate as OEM stock recovery image (requires OEM_BOOT at 0x1FC00; skips OpenWrt cs6c/fwtool markers)")
    p.add_argument("--allow-routed", action="store_true",
                   help="warn instead of aborting if route to router_ip is outside its /24 subnet")
    p.add_argument("--timeout", type=float, default=2.0, help="per-packet timeout in seconds")
    p.add_argument("--retries", type=int, default=8, help="retries per packet")
    args = p.parse_args(argv)

    if not os.path.isfile(args.image):
        sys.exit("ERROR: No such file: %s" % args.image)

    with open(args.image, "rb") as f:
        img = f.read()

    expected_sha = args.sha256
    if expected_sha is None and args.sha256sums:
        try:
            expected_sha = lookup_sha256_in_sums(args.sha256sums, args.image)
        except (OSError, ImageValidationError) as e:
            sys.exit("ERROR: %s" % e)

    try:
        actual_sha = validate_recovery_image(
            img, expected_sha256=expected_sha, stock_recovery=args.stock_recovery
        )
    except ImageValidationError as e:
        sys.exit("ERROR: Incompatible image: %s" % e)

    print("Image verified: %s (%d bytes)" % (args.image, len(img)))
    print("SHA-256: %s" % actual_sha)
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


if __name__ == "__main__":
    main()
