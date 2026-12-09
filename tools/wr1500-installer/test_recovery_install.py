#!/usr/bin/env python3
"""Unit tests and localhost TFTP server emulator tests for recovery_install.py."""

import hashlib
import json
import os
import socket
import struct
import tempfile
import threading
import unittest
import zlib
from unittest import mock

import recovery_install as ri


def _build_fwtool_trailer(meta_obj):
    raw_json = (json.dumps(meta_obj) + "\n").encode("utf-8")
    entry = b"\x00" * 8 + raw_json
    tlen = len(entry) + 16
    return entry + struct.pack(">4sIII", ri.FWTOOL_MAGIC, 0x12345678, 0x01000000, tlen)


def _build_uimage_and_cvimg(body_sqfs, sig=ri.CVIMG_OPENWRT_SIG, burn_addr=ri.WR1500_BURN_ADDR,
                            start_addr=ri.WR1500_LOAD_ADDR, arch=ri.UIMAGE_ARCH_MIPS, name=b"MIPS OpenWrt"):
    if len(body_sqfs) % 2 != 0:
        body_sqfs += b"\x00"
    # Fix 16-bit Realtek checksum so sum16(body) == 0
    s16 = sum(struct.unpack(">%dH" % (len(body_sqfs) // 2), body_sqfs)) & 0xFFFF
    pad16 = (-s16) & 0xFFFF
    body = body_sqfs + struct.pack(">H", pad16)

    cvimg = struct.pack(">4sIII", sig, start_addr, burn_addr, len(body)) + body
    dcrc = zlib.crc32(cvimg) & 0xFFFFFFFF
    hdr = bytearray(struct.pack(
        ">IIIIIIIBBBB32s",
        0x27051956, 0, 0, len(cvimg), 0x80100000, 0x80100000, dcrc,
        5, arch, 2, 0, name[:32].ljust(32, b"\x00")
    ))
    hcrc = zlib.crc32(hdr) & 0xFFFFFFFF
    hdr[4:8] = struct.pack(">I", hcrc)
    return bytes(hdr) + cvimg


def make_valid_openwrt_recovery(extra_payload=b"X" * 2048, meta_override=None, pad_to_multiple=None):
    buf = bytearray(ri.PAYLOAD_OFS)
    buf[ri.OEM_BOOT_OFS:ri.OEM_BOOT_OFS + 8] = b"OEM_BOOT"
    sqfs = ri.SQUASHFS_MAGIC + extra_payload
    uimage_payload = _build_uimage_and_cvimg(sqfs)
    meta = meta_override if meta_override is not None else {"metadata_version": "1.1"}
    trailer = _build_fwtool_trailer(meta)
    img = bytes(buf) + uimage_payload + trailer
    if pad_to_multiple:
        rem = len(img) % pad_to_multiple
        if rem:
            pad_len = pad_to_multiple - rem
            img = bytes(buf) + _build_uimage_and_cvimg(sqfs + b"\x00" * pad_len) + trailer
    return img


def make_valid_stock_r76_recovery():
    buf = bytearray(ri.PAYLOAD_OFS)
    buf[ri.OEM_BOOT_OFS:ri.OEM_BOOT_OFS + 17] = b"OEM_BOOT 00000002"
    sqfs = ri.SQUASHFS_MAGIC + b"\x55" * 2048
    uimage_payload = _build_uimage_and_cvimg(sqfs, sig=ri.CVIMG_STOCK_SIG, name=b"R76")
    meta = {
        "metadata_version": "1.1",
        "compat_version": "1.0",
        "supported_devices": ["R76"],
        "version": {"dist": "OpenWrt", "version": "21.02-SNAPSHOT", "revision": "2.3.14", "board": "R76"},
    }
    return bytes(buf) + uimage_payload + _build_fwtool_trailer(meta)


class MockTFTPServer:
    """Minimal UDP TFTP write-only emulator with fault-injection hooks."""

    def __init__(self, send_dup_ack_on_block=None, send_error_on_block=None, drop_after_block=None):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.sock.settimeout(3.0)
        self.received = bytearray()
        self.data_packets_seen = []
        self.send_dup_ack_on_block = send_dup_ack_on_block
        self.send_error_on_block = send_error_on_block
        self.drop_after_block = drop_after_block
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop = True
        self._thread.join(timeout=2.0)
        self.sock.close()

    def _run(self):
        while not self._stop:
            try:
                pkt, client = self.sock.recvfrom(2048)
            except (socket.timeout, OSError):
                return
            op = struct.unpack("!H", pkt[:2])[0]
            if op == ri.TFTP_WRQ:
                self.sock.sendto(struct.pack("!HH", ri.TFTP_ACK, 0), client)
                break

        expected_blk = 1
        dup_sent = False
        while not self._stop:
            try:
                pkt, addr = self.sock.recvfrom(2048)
            except (socket.timeout, OSError):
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
            if self.drop_after_block is not None and blk > self.drop_after_block:
                # Simulate mid-transfer link drop / bootloader hang
                continue

            if blk == expected_blk:
                self.received.extend(chunk)
                if self.send_dup_ack_on_block == blk and not dup_sent:
                    dup_sent = True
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

    def test_require_sha256_mandatory(self):
        img = make_valid_openwrt_recovery()
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(img, expected_sha256=None, require_sha256=True)

        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "recovery.bin")
            with open(p, "wb") as f:
                f.write(img)
            with self.assertRaises(SystemExit):
                ri.main([p, "--dry-run"])

    def test_cli_dry_run_makes_zero_network_calls(self):
        img = make_valid_openwrt_recovery()
        sha = hashlib.sha256(img).hexdigest()
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin")
            sums = os.path.join(td, "sha256sums")
            prof = os.path.join(td, "profiles.json")
            with open(p, "wb") as f:
                f.write(img)
            with open(sums, "w", encoding="utf-8") as f:
                f.write(f"{sha} *{os.path.basename(p)}\n")
            with open(prof, "w", encoding="utf-8") as f:
                json.dump({
                    "profiles": {
                        "cudy_wr1500": {
                            "supported_devices": ["cudy,wr1500", "R76"],
                            "images": [{"type": "recovery", "sha256": sha}],
                        }
                    }
                }, f)
            with mock.patch("socket.socket", side_effect=AssertionError("socket called during --dry-run")):
                rc = ri.main([p, "--sha256sums", sums, "--dry-run"])
            self.assertEqual(rc, 0)

    def test_reject_wrong_sha256(self):
        img = make_valid_openwrt_recovery()
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(img, expected_sha256="0" * 64)

    def test_reject_wrong_supported_devices_and_profiles_mismatch(self):
        img = make_valid_openwrt_recovery(meta_override={"metadata_version": "1.1", "supported_devices": ["cudy,wr3000"]})
        sha = hashlib.sha256(img).hexdigest()
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(img, expected_sha256=sha)

        good_img = make_valid_openwrt_recovery()
        good_sha = hashlib.sha256(good_img).hexdigest()
        with tempfile.TemporaryDirectory() as td:
            prof = os.path.join(td, "profiles.json")
            with open(prof, "w", encoding="utf-8") as f:
                json.dump({"profiles": {"cudy_wr1500": {"supported_devices": ["other,board"], "images": []}}}, f)
            with self.assertRaises(ri.ImageValidationError):
                ri.validate_recovery_image(good_img, expected_sha256=good_sha, profiles_path=prof)

    def test_reject_sysupgrade_initramfs_and_l101_mid_flash(self):
        bad = ri.UIMAGE_MAGIC + b"\x00" * (ri.PAYLOAD_OFS + 128)
        sha = hashlib.sha256(bad).hexdigest()
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bad, expected_sha256=sha)

        good = make_valid_openwrt_recovery()
        good_sha = hashlib.sha256(good).hexdigest()
        for bad_name in ("openwrt-cudy_wr1500-squashfs-sysupgrade.bin",
                         "openwrt-cudy_wr1500-initramfs-kernel.bin",
                         "intermediate-WR1500-L101-1.0.4-mid-flash.bin"):
            with self.assertRaises(ri.ImageValidationError):
                ri.validate_recovery_image(good, expected_sha256=good_sha, image_name=bad_name)

    def test_reject_corrupt_uimage_crc_and_cvimg_checksum_and_burn_addr(self):
        good = bytearray(make_valid_openwrt_recovery())
        # Corrupt uImage data byte (breaks both dcrc and cs6c sum16)
        good[ri.PAYLOAD_OFS + 100] ^= 0xFF
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bytes(good), expected_sha256=hashlib.sha256(good).hexdigest())

        wrong_burn = bytearray(ri.PAYLOAD_OFS)
        wrong_burn[ri.OEM_BOOT_OFS:ri.OEM_BOOT_OFS + 8] = b"OEM_BOOT"
        wrong_burn += _build_uimage_and_cvimg(ri.SQUASHFS_MAGIC + b"A" * 2048, burn_addr=0x50000)
        wrong_burn += _build_fwtool_trailer({"metadata_version": "1.1"})
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bytes(wrong_burn), expected_sha256=hashlib.sha256(wrong_burn).hexdigest())

    def test_reject_oversized_firmware_partition(self):
        oversized = bytearray(ri.PAYLOAD_OFS + ri.FIRMWARE_PART_MAX + 1)
        oversized[ri.OEM_BOOT_OFS:ri.OEM_BOOT_OFS + 8] = b"OEM_BOOT"
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(bytes(oversized), expected_sha256=hashlib.sha256(oversized).hexdigest(), stock_recovery=True)

    def test_reject_missing_fwtool_metadata(self):
        img = bytearray(make_valid_openwrt_recovery())
        img = bytes(img[:-64]) + b"\x00" * 64
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(img, expected_sha256=hashlib.sha256(img).hexdigest())

    def test_valid_stock_r76_recovery(self):
        stock = make_valid_stock_r76_recovery()
        sha = hashlib.sha256(stock).hexdigest()
        with self.assertRaises(ri.ImageValidationError):
            ri.validate_recovery_image(stock, expected_sha256=sha, stock_recovery=False)
        self.assertEqual(ri.validate_recovery_image(stock, expected_sha256=sha, stock_recovery=True), sha)

    def test_tftp_emulator_full_transfer_exact_512_multiple_and_dup_ack(self):
        img = make_valid_openwrt_recovery(pad_to_multiple=ri.TFTP_BLKSIZE)
        self.assertEqual(len(img) % ri.TFTP_BLKSIZE, 0)
        srv = MockTFTPServer(send_dup_ack_on_block=2)
        srv.start()
        try:
            sent = ri.tftp_put(img, "127.0.0.1", "recovery.bin", port=srv.port, timeout=1.0, retries=3, quiet=True)
            self.assertEqual(sent, len(img))
            self.assertEqual(bytes(srv.received), img)
            self.assertEqual(srv.data_packets_seen.count(2), 1)
        finally:
            srv.stop()

    def test_tftp_emulator_aborts_on_tftp_err_and_interrupted_transfer(self):
        img = make_valid_openwrt_recovery(extra_payload=b"B" * 2048)
        srv_err = MockTFTPServer(send_error_on_block=2)
        srv_err.start()
        try:
            with self.assertRaises(RuntimeError) as ctx:
                ri.tftp_put(img, "127.0.0.1", "recovery.bin", port=srv_err.port, timeout=0.5, retries=2, quiet=True)
            self.assertIn("Disk full", str(ctx.exception))
        finally:
            srv_err.stop()

        srv_drop = MockTFTPServer(drop_after_block=3)
        srv_drop.start()
        try:
            with self.assertRaises(RuntimeError) as ctx:
                ri.tftp_put(img, "127.0.0.1", "recovery.bin", port=srv_drop.port, timeout=0.15, retries=2, quiet=True)
            self.assertIn("block 4 not acknowledged", str(ctx.exception))
        finally:
            srv_drop.stop()

    def test_wrong_ip_ack_ignored(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(0.25)
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sender.sendto(struct.pack("!HH", ri.TFTP_ACK, 0), sock.getsockname())
            with self.assertRaises(socket.timeout):
                ri._recv_matching_ack(sock, 0, "192.168.1.6")
        finally:
            sender.close()
            sock.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
