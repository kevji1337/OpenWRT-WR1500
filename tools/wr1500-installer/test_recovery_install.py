#!/usr/bin/env python3
"""Unit tests and localhost TFTP server emulator tests for recovery_install.py."""

import hashlib
import os
import socket
import struct
import tempfile
import threading
import unittest

import recovery_install as ri


def make_valid_openwrt_recovery(extra_payload=b"X" * 2048):
    buf = bytearray(ri.PAYLOAD_OFS)
    buf[ri.OEM_BOOT_OFS:ri.OEM_BOOT_OFS + 8] = b"OEM_BOOT"
    # uImage (64 B) + cs6c + hsqs + fwtool metadata
    uimage = ri.UIMAGE_MAGIC + b"\x00" * 60
    cvimg = ri.CVIMG_SIG + b"\x00" * 12
    sqfs = ri.SQUASHFS_MAGIC + extra_payload
    trailer = b'{"metadata_version": "1.1"}\n'
    return bytes(buf) + uimage + cvimg + sqfs + trailer


class MockTFTPServer:
    """Minimal UDP TFTP write-only emulator with fault-injection hooks."""

    def __init__(self, send_dup_ack_on_block=None, send_error_on_block=None, spoof_initial_ack=False):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.sock.settimeout(3.0)
        self.received = bytearray()
        self.data_packets_seen = []
        self.send_dup_ack_on_block = send_dup_ack_on_block
        self.send_error_on_block = send_error_on_block
        self.spoof_initial_ack = spoof_initial_ack
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop = True
        self._thread.join(timeout=2.0)
        self.sock.close()

    def _run(self):
        # Wait for WRQ
        while not self._stop:
            try:
                pkt, client = self.sock.recvfrom(2048)
            except socket.timeout:
                return
            op = struct.unpack("!H", pkt[:2])[0]
            if op == ri.TFTP_WRQ:
                if self.spoof_initial_ack:
                    # Also bind a second socket on 127.0.0.2 if supported? Not needed: test wrong IP logic directly or error
                    pass
                self.sock.sendto(struct.pack("!HH", ri.TFTP_ACK, 0), client)
                break

        expected_blk = 1
        dup_sent = False
        while not self._stop:
            try:
                pkt, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                return
            if addr != client:
                continue
            op, blk = struct.unpack("!HH", pkt[:4])
            if op != ri.TFTP_DATA:
                continue
            self.data_packets_seen.append(blk)
            chunk = pkt[4:]
            if self.send_error_on_block == blk:
                err_pkt = struct.pack("!HH", ri.TFTP_ERR, 3) + b"Disk full\0"
                self.sock.sendto(err_pkt, client)
                return

            if blk == expected_blk:
                self.received.extend(chunk)
                if self.send_dup_ack_on_block == blk and not dup_sent:
                    dup_sent = True
                    # Send stale ACK(blk-1) BEFORE real ACK(blk) to ensure client ignores dup without re-sending DATA!
                    self.sock.sendto(struct.pack("!HH", ri.TFTP_ACK, (blk - 1) & 0xFFFF), client)
                self.sock.sendto(struct.pack("!HH", ri.TFTP_ACK, blk & 0xFFFF), client)
                expected_blk += 1
                if len(chunk) < ri.TFTP_BLKSIZE:
                    return


class RecoveryInstallerTests(unittest.TestCase):
    def test_valid_openwrt_recovery_and_sha256(self):
        img = make_valid_openwrt_recovery()
        sha = hashlib.sha256(img).hexdigest()
        got = ri.validate_recovery_image(img, expected_sha256=sha)
        self.assertEqual(got, sha)

    def test_reject_wrong_sha256(self):
        img = make_valid_openwrt_recovery()
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(img, expected_sha256="0" * 64)

    def test_reject_sysupgrade_or_stock_web_image_without_oem_boot(self):
        bad = ri.UIMAGE_MAGIC + b"\x00" * (ri.PAYLOAD_OFS + 128)
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bad)
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bad, stock_recovery=True)

    def test_reject_oversized_firmware_partition(self):
        oversized = bytearray(ri.PAYLOAD_OFS + ri.FIRMWARE_PART_MAX + 1)
        oversized[ri.OEM_BOOT_OFS:ri.OEM_BOOT_OFS + 8] = b"OEM_BOOT"
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bytes(oversized), stock_recovery=True)

    def test_reject_missing_fwtool_metadata(self):
        img = bytearray(make_valid_openwrt_recovery())
        img = bytes(img[:-64]) + b"\x00" * 64
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(img)

    def test_stock_recovery_allowed_with_flag(self):
        stock = bytearray(ri.PAYLOAD_OFS + 4096)
        stock[ri.OEM_BOOT_OFS:ri.OEM_BOOT_OFS + 8] = b"OEM_BOOT"
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bytes(stock), stock_recovery=False)
        ri.validate_recovery_image(bytes(stock), stock_recovery=True)

    def test_sha256sums_lookup_for_recovery_bin(self):
        img = make_valid_openwrt_recovery()
        sha = hashlib.sha256(img).hexdigest()
        with tempfile.TemporaryDirectory() as td:
            sums = os.path.join(td, "sha256sums")
            with open(sums, "w", encoding="utf-8") as f:
                f.write(f"{sha} *openwrt-cudy_wr1500-squashfs-recovery.bin\n")
            self.assertEqual(ri.lookup_sha256_in_sums(sums, os.path.join(td, "recovery.bin")), sha)

    def test_tftp_emulator_full_transfer_and_duplicate_ack_handling(self):
        img = make_valid_openwrt_recovery(extra_payload=b"A" * 2000)
        srv = MockTFTPServer(send_dup_ack_on_block=2)
        srv.start()
        try:
            sent = ri.tftp_put(img, "127.0.0.1", "recovery.bin", port=srv.port, timeout=1.0, retries=3, quiet=True)
            self.assertEqual(sent, len(img))
            self.assertEqual(bytes(srv.received), img)
            # Ensure block 2 was NOT resent when stale ACK(1) arrived (no Sorcerer's Apprentice)
            self.assertEqual(srv.data_packets_seen.count(2), 1)
        finally:
            srv.stop()

    def test_tftp_emulator_aborts_on_tftp_err(self):
        img = make_valid_openwrt_recovery(extra_payload=b"B" * 2000)
        srv = MockTFTPServer(send_error_on_block=2)
        srv.start()
        try:
            with self.assertRaises(RuntimeError) as ctx:
                ri.tftp_put(img, "127.0.0.1", "recovery.bin", port=srv.port, timeout=1.0, retries=2, quiet=True)
            self.assertIn("Disk full", str(ctx.exception))
        finally:
            srv.stop()

    def test_wrong_ip_ack_ignored(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(0.3)
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sender.sendto(struct.pack("!HH", ri.TFTP_ACK, 0), sock.getsockname())
            with self.assertRaises(socket.timeout):
                # Expecting 192.168.1.6 while packet came from 127.0.0.1 -> must be ignored!
                ri._recv_matching_ack(sock, 0, "192.168.1.6")
        finally:
            sender.close()
            sock.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
