# Hardware Validation Plan — Cudy WR1500 V1.0 EU (`R76`)

> [!CAUTION]
> **NO PHYSICAL ROUTER HAS BEEN FLASHED OR TESTED IN THIS AUDIT.**
> Automated static checks, TFTP emulator tests (`13/13`), and Linux netns WireGuard leak tests (`29/29`) cannot emulate RTL8197FH SPI-NOR flash timing, RTL8832BR PCIe RF calibration, RTL8367RB-VC switch ASIC offloading behavior, MIPS 24Kc WireGuard encryption throughput, or thermal dissipation.

---

## 1. Mandatory Pre-Flash Gates (Do Not Skip)

1. **Confirm exact hardware model & revision:** Bottom sticker must state **Cudy WR1500 V1.0 (EU)** / `R76` (RTL8197FH-VE5-CG, RTL8367RB-VC, RTL8832BR). Do **NOT** flash onto V2/AX1500 or non-`R76` hardware.
2. **Stage verified stock rollback firmware BEFORE flashing OpenWrt:**
   - Verified official rollback binary: `WR1500-R76-2.3.14-20261125-184700-flash.bin` (`15,184,116` B, SHA-256 `15244ec9efc444f2fd959221b3389ab3f78a27d039d4007fdb8ad7e6b5c7251d`, verified `OEM_BOOT 00000002` @ `0x1FC00`, `cr6c`, `R76`).
   - Run offline pre-check:
     ```sh
     python3 tools/wr1500-installer/recovery_install.py WR1500-R76-2.3.14-20261125-184700-flash.bin \
       --stock-recovery --sha256 15244ec9efc444f2fd959221b3389ab3f78a27d039d4007fdb8ad7e6b5c7251d --dry-run
     ```
   - Never use `intermediate-WR1500-L101-1.0.4-...-mid-flash.bin` for TFTP recovery (blocked by installer; incompatible flash layout).
3. **Verify final Phase 3 OpenWrt `recovery.bin` offline:**
   ```sh
   python3 tools/wr1500-installer/recovery_install.py <recovery.bin> --sha256sums sha256sums --profiles profiles.json --dry-run
   ```

---

## 2. Controlled First Flash & Immediate Factory Backup

1. Connect Ethernet directly to router **WAN** port (`192.168.1.50/24` static on PC, Wi-Fi off). Hold **RESET** on power-on for `> 5s` until recovery mode listens on `192.168.1.6`.
2. Flash via hardened installer (`tools/wr1500-installer/recovery_install.py <recovery.bin> 192.168.1.6 --sha256sums sha256sums --profiles profiles.json`).
3. **Wait >= 3–4 minutes without touching power** after TFTP ends (U-Boot flashes SPI-NOR `0x40000..` asynchronously after final ACK).
4. Re-connect PC to **LAN1–LAN3** (DHCP -> `192.168.1.1`). Confirm Wi-Fi starts **disabled** and access over **Ethernet only**; immediately set a strong `root` password via SSH (`dropbear` is bound to `lan` only) or HTTPS LuCI.
5. **Back up untouched read-only MTD partitions off-device by label immediately:**
   ```sh
   cat /proc/mtd
   mkdir -p /tmp/mtd_backup
   awk -F'[: "]+' '/^(mtd[0-9]+):/ {
     lbl=$4; dev=$1;
     if (lbl == "u-boot" || lbl == "cfg" || lbl == "bdinfo" || lbl == "reserved" || lbl == "cpuclk")
       printf "dd if=/dev/%s of=/tmp/mtd_backup/%s_%s.bin bs=4096\n", dev, dev, lbl
   }' /proc/mtd | sh
   sha256sum /tmp/mtd_backup/*.bin
   cudy-bdinfo-read -i /dev/mtd2
   ```
   Copy `/tmp/mtd_backup/*.bin` off the router via `scp`.

---

## 3. Physical Hardware Test Matrix

| Category | Exact Bench Commands / Procedure | Pass Criteria |
|---|---|---|
| **Kernel Hardening, Memory & Storage** | `zcat /proc/config.gz \| grep -E 'STACKPROTECTOR\|KALLSYMS\|SOFTLOCKUP\|PREEMPT'`; `free -m`; `df -h`; `dmesg \| grep -iE 'bug\|oops\|unalign\|ramoops\|warn'` | `STACKPROTECTOR_STRONG=y`, `KALLSYMS=y`; >= 60 MiB idle RAM free; >= 5.5 MiB writable `/overlay` free; zero kernel oops/BUG/unhandled alignment traps. |
| **WPS Failsafe & Watchdog** | Check default clock (`1000 MHz`), verify `rtl819x_wdt` active (`/dev/watchdog`), test WPS button held at boot forces `1000 MHz`. Leave overclock (`1200 MHz`) **disabled**. | Clean watchdog reset; WPS failsafe works; stable operation at stock `1000 MHz`. |
| **Ethernet & RTL8367RB DSA** | Verify `lan1`..`lan3` & `wan` link negotiation (`ethtool`), VLAN isolation, `uci get firewall.@defaults[0].flow_offloading` (`0`) & `flow_offloading_hw` (`0`), bi-dir `iperf3` LAN↔WAN (`PPPoE` / DHCP). | Zero `rtl8197f_eth` TX timeouts (`NETDEV WATCHDOG`); no cross-port switch leakage; stable TCP/UDP forwarding. |
| **2.4 GHz (`rtw88`) & 5 GHz (`rtw89`)** | Configure WPA2-AES/WPA3-SAE via LAN LuCI, connect `>= 4` mixed clients (including PSM phones), run 60+ min bi-dir `iperf3` + roam/reconnect cycles. Monitor `/sys/kernel/debug/ieee80211/*/netdev:*/...` and `dmesg`. | Zero DMA stalls, no `rtw89` `rx_tag_late`/`rx_tag_dropped` runaway, no `skb`/memory leak trend (`free -m` & `/proc/slabinfo` stable), no softlockup panics. |
| **PPPoE + WireGuard + PBR + Kill Switch (`24/7` readiness)** | Configure real PPPoE + WG peer + `.by`/`.ru`/`.бел` `DIRECT` rules in LuCI **WR1500 VPN**. Test all 3 modes (`Split Tunneling`, `Full VPN`, `Direct / VPN Off`). Capture `tcpdump -ni pppoe-wan` during: `ip link set wg0 down`, `/etc/init.d/firewall restart`, PPPoE reconnect, and power reboot. Measure **real** WG vs Direct throughput (`iperf3`) and CPU load (`top` / `mpstat` / `softirq`). | **0** unauthorized packets on `pppoe-wan` during tunnel failure/reloads; `.by`/`.ru` DIRECT works in Split mode even with `wg0` down; LuCI reflects accurate handshake/state; measured VPN throughput, latency jitter under 500 Mbps WAN + CAKE/no-CAKE documented factually. |
| **Sysupgrade & Rollback Drill** | Perform LuCI `sysupgrade` keeping settings (`-c`), verify `/overlay` and `wr1500_vpn` rules persist; verify TFTP rollback cleanly restores Cudy `2.3.14` and back to OpenWrt. | Zero config corruption, clean reboot, verified working emergency TFTP path. |

---

## 4. Abort / Return-to-Stock Criteria
- Missing factory MACs or 5 GHz RF calibration from `cfg`/`bdinfo`.
- Repeated `softlockup` panics, `pcie-realtek` link-down panics, or `rtw88`/`rtw89` hangs under normal multi-client Wi-Fi traffic.
- Excessive SoC thermal throttling or instability even at stock `1000 MHz`.
- Any observed WAN packet leak when WireGuard is down under `Split Tunneling` or `Full VPN` mode.
