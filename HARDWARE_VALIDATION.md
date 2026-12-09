# Hardware Validation Plan — Cudy WR1500 V1.0 EU

> [!CAUTION]
> **NO PHYSICAL ROUTER HAS BEEN FLASHED OR TESTED IN THIS AUDIT.**
> Treat commit `94ce869aa1` (`wr1500-hardened-SNAPSHOT`) as an **experimental candidate** for controlled bench testing with Ethernet + TFTP recovery standby.

---

## 1. Mandatory Pre-Flash Gates (DO NOT SKIP)

1. **Verify exact hardware sticker & revision:** Bottom label must state **Cudy WR1500 V1.0 (EU)** (`R76`, RTL8197FH-VE5-CG + RTL8832BR). Do **NOT** flash onto WR1500 V2 or AX1500.
2. **Download & inspect Stock Recovery Firmware for rollback BEFORE flashing:**
   - Vendor file referenced on Cudy downloads: `WR1500-R76-2.3.10-20251215-170019-flash.zip` (not downloaded/inspected during audit!).
   - Extract the binary inside that `.zip` and verify **before flashing OpenWrt** whether it contains `OEM_BOOT` at offset `0x1FC00` (`python3 tools/wr1500-installer/recovery_install.py <stock_bin> --stock-recovery --dry-run` or inspect header):
     ```sh
     python3 -c 'd=open("stock.bin","rb").read(); print(len(d), d[0x1FC00:0x1FC10])'
     ```
   - **Blocker rule:** If the extracted stock `.bin` does **NOT** have `OEM_BOOT` at `0x1FC00`, it is a web-upgrade image, **not** a TFTP recovery image. Do **NOT** rely on it for TFTP rollback until an authentic TFTP-compatible stock recovery binary (`OEM_BOOT`) is obtained, or ensure you first capture full `mtd0..mtd4` backups once OpenWrt boots.
3. **Verify hardened artifact integrity:** Confirm `openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin` matches SHA-256 `de22f547bc51429c8070addc3c9a87c62623ca1e8922aa17aedb3752898344d0` (`10,944,571` B) and passes `tools/wr1500-installer/recovery_install.py <file> --sha256sums sha256sums --dry-run`.

---

## 2. Controlled Initial Flash & Factory Backup

1. Connect PC to the router's **WAN** port (`eth` set to static `192.168.1.10/24`), keep router powered off, hold **Reset** button while powering on for `> 5s` until bootloader TFTP indicator blinks.
2. Run `python3 tools/wr1500-installer/recovery_install.py openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin 192.168.1.6 --sha256sums sha256sums`.
3. **Do NOT touch power for 3+ minutes** after TFTP transfer completes (U-Boot writes `0x40000..` asynchronously after ACK).
4. Re-cable PC to a **LAN** port (`DHCP`), wait for `192.168.1.1` (Wi-Fi starts disabled by design), set `root` password via SSH/HTTPS LuCI immediately.
5. **Mandatory immediate factory MTD backup (save off-device + verify SHA-256):**
   ```sh
   cat /proc/mtd
   dd if=/dev/mtd0 of=/tmp/mtd0_uboot.bin
   dd if=/dev/mtd1 of=/tmp/mtd1_cfg.bin
   dd if=/dev/mtd2 of=/tmp/mtd2_bdinfo.bin
   dd if=/dev/mtd4 of=/tmp/mtd4_reserved.bin
   cudy-bdinfo-read -i /dev/mtd2
   ```
   Confirm `mtd0` (`0x20000`), `mtd1` (`0x10000`), `mtd2` (`0x10000`), `mtd4` (`0x10000`) are intact and readable, and `dmesg` shows valid MACs + `rtl8365mb` port mapping (`lan1..lan3`, `wan`).

---

## 3. Functional, Stability & Hardening Verification Suite

| Area | Check / Command | Pass Criteria |
|---|---|---|
| **Kernel Hardening & Memory** | `zcat /proc/config.gz` (or `/sys/kernel`), `free -m`, `dmesg` | Verify `STACKPROTECTOR_STRONG`, `KALLSYMS`, no oops/BUG/unhandled unaligned trap; idle free RAM documented. |
| **WPS Clock Failsafe & Watchdog** | Hold WPS button on power-on -> `cat /sys/kernel/debug/...` / `cpuclk`; trigger softlockup/watchdog check | Boot forces `1000 MHz` when WPS held; watchdog resets cleanly; keep default clock `1000 MHz` for baseline soak. |
| **Ethernet & DSA Isolation** | Link test on `lan1..lan3` and `wan`; VLAN isolation check; `iperf3` LAN↔WAN (`1 Gbps`) | Zero TX timeouts (`rtl8197f_eth`); correct port-to-switch mapping; verify `flow_offloading=0`. |
| **Wi-Fi 2.4G (`rtw88`) & 5G (`rtw89`)** | Configure WPA2/WPA3, connect multiple STAs + sleeping mobile clients; stress bidirectional `iperf3` | Check `dmesg` and debugfs (`rx_tag_late`, `rx_tag_dropped`, `ps_buffer/*`); zero RX stall or `rtw_warn` flood; measure `softlockup` stability. |
| **PPPoE + WireGuard + PBR + Kill Switch** | Apply `profiles/wr1500-vpn-pbr/` with sanitized real credentials; run `verify-profile.sh` | Confirm allowed `.by`/`.ru` bypass WAN directly; all other IPv4 flows go via `wg0`. Disconnect `wg0` (`ip link set wg0 down`), reload `fw4`, reconnect PPPoE: verify via `tcpdump -ni pppoe-wan` **zero** non-exempt IPv4, IPv6, or DNS `53`/`853` packets egress WAN while exempt BY/RU continues working. |
| **Soak, Throughput & Sysupgrade** | 24h continuous mixed wired+5G load + torrent/streaming + gaming ping (`mtr`); test `sysupgrade` keeping `/etc/config` + `reboot` loop (5x) | Latency jitter < baseline, zero silent reboots (`ramoops` empty), settings preserved, `overlay` wear normal. |

---

## 4. Rollback & Abort Criteria

- **Immediate abort:** Any flash write error on `mtd`, missing MAC/calibration from `cfg`/`bdinfo`, repeated `softlockup` panics under normal traffic, 5 GHz PCIe bus hang/reset loop, or any detected IPv4/IPv6/DNS packet leak past `wan` during Kill Switch tests.
- **Rollback method:** Enter U-Boot TFTP recovery (`Reset > 5s`, `192.168.1.6` via WAN) and flash verified stock Cudy `recovery.bin` (containing `OEM_BOOT` at `0x1FC00`) or prior known-good OpenWrt `recovery.bin`.
