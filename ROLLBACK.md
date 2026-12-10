# Stock Firmware Recovery & Rollback Guide — Cudy WR1500 V1.0 EU (`R76`)

> [!CAUTION]
> **Physical flashing was NOT performed during this audit.** All offsets, checksums, and `OEM_BOOT` markers below were verified directly against the downloaded vendor archives, OpenWrt build recipes ([`target/linux/realtek/image/rtl8197f.mk`](target/linux/realtek/image/rtl8197f.mk)), Device Tree ([`rtl8197fh_cudy_wr1500.dts`](target/linux/realtek/dts/rtl8197fh_cudy_wr1500.dts)), and the offline `--dry-run` validator in [`tools/wr1500-installer/recovery_install.py`](tools/wr1500-installer/recovery_install.py). Actual TFTP flashing onto hardware remains unverified until physical bench testing.

---

## 1. SPI-NOR Flash Partition Map (`16 MiB` / `16,777,216` B)

Defined in `target/linux/realtek/dts/rtl8197fh_cudy_wr1500.dts` (`partition@0`–`partition@ff0000`, `jedec,spi-nor` @ `25 MHz`):

| Flash Offset | Size | DTS Label | OpenWrt Permission | Contents & Purpose | Touched by OpenWrt Flash? |
|---|---|---|---|---|---|
| `0x00000000`–`0x00020000` | `128 KiB` (`0x20000`) | `u-boot` | `read-only` | Vendor Realtek/Cudy boot code (includes TFTP recovery client) | **NO** (`read-only`) |
| `0x00020000`–`0x00030000` | `64 KiB` (`0x10000`) | `cfg` | `read-only` | Realtek hardware calibration, base MAC (`+0x7`), 5 GHz XTAL/TSSI RF calibration (`+0x14`, `+0x16`, `+0xf4`, `+0x1b8`) | **NO** (`read-only`) |
| `0x00030000`–`0x00040000` | `64 KiB` (`0x10000`) | `bdinfo` | `read-only` | DES-encrypted Cudy factory info (model/HW revision, default Wi-Fi PSK), parsed by `cudy-bdinfo-read` | **NO** (`read-only`) |
| `0x00040000`–`0x00fe0000` | `16,000 KiB` (`0xfa0000` = `16,384,000` B) | `firmware` | Read/Write (`denx,uimage`) | Bootable kernel (`cvimg` `cs6c` / `cr6c`) + SquashFS rootfs + dynamically split `rootfs_data` (`JFFS2` overlay) | **YES** (overwritten during `recovery.bin` / `sysupgrade.bin`) |
| `0x00fe0000`–`0x00ff0000` | `64 KiB` (`0x10000`) | `reserved` | `read-only` | Vendor JFFS2 factory `"default"` marker block | **NO** (`read-only`) |
| `0x00ff0000`–`0x01000000` | `64 KiB` (`0x10000`) | `cpuclk` | Read/Write | Stored CPU frequency setting (`luci-app-cpuclk` / `300-05`; empty JFFS2 on stock) | **Not written** during flash; written only if `luci-app-cpuclk` changes clock |

### Recovery Payload Alignment (`0x30000` vs Flash `0x40000`)
- TFTP `recovery.bin` has a `192 KiB` (`0x30000` B) header block containing `OEM_BOOT` at offset **`0x1FC00`** (`127 KiB`).
- The Cudy `u-boot` recovery handler checks `OEM_BOOT` at `0x1FC00` and `fwtool` `"metadata_version"` at the trailer, then strips the first `0x30000` bytes and writes the remaining payload (`<= 16,384,000` B) starting at SPI-NOR offset **`0x40000`** (`firmware` partition).
- Therefore `u-boot` (`0x0..0x20000`), `cfg` (`0x20000..0x30000`), `bdinfo` (`0x30000..0x40000`), and `reserved` (`0xfe0000..0xff0000`) are **NOT overwritten** by `recovery.bin` or `sysupgrade.bin` unless payload exceeds `0xfa0000` (which OpenWrt `check-size` and `recovery_install.py` strictly reject).

---

## 2. Official Cudy WR1500 V1.0 EU Stock Images Verified

Downloaded from Cudy EU (`https://www.cudy.com/en-eu/pages/download-center/wr1500-1-0`) and inspected byte-by-byte:

| Vendor Binary | Size | SHA-256 | `@0x1FC00` | `@0x30000` / `@0x30040` | `hsqs` Offset | `fwtool` Trailer (`FWx0`) | TFTP Rollback Compatible? |
|---|---|---|---|---|---|---|---|
| `WR1500-R76-2.3.14-20261125-184700-flash.bin` (from `...2.3.14...-flash.zip`, `14,648,919` B, ZIP SHA-256 `f264b7dfc572f95b99333cafbd9d7f2889b83d39f9cd80c2752466caf8381485`) | `15,184,116` B (payload `14,987,508` B `< 16,384,000` B) | `15244ec9efc444f2fd959221b3389ab3f78a27d039d4007fdb8ad7e6b5c7251d` | `OEM_BOOT 00000002` | `uImage` (`27051956`) + `cr6c` (`burn=0x40000`) | `0x2a0000` | `"supported_devices":["R76"]`, `"revision":"2.3.14"` | **YES (Recommended target for rollback)** |
| `WR1500-R76-2.3.1-20250328-195333-flash.bin` (from `m_upgrade_WR1500_1.0_2.3.1_20250328_22097.zip`, `25,090,748` B, ZIP SHA-256 `9c646cedf4d64ab329e2b3c887d07db54b5cdea7f457fac8eb400feb32649ca1`) | `15,331,571` B (payload `15,134,963` B) | `7ae1bef4564fe8fabfda7b5e177cff4da1ed971b1551e268d0619514fb35ffe1` | `OEM_BOOT 00000001` | `uImage` (`name="R76"`) + `cr6c` | `0x2a0000` | `"supported_devices":["R76"]`, `"revision":"2.3.1"` | **YES** |
| `intermediate-WR1500-L101-1.0.4-20241205-747393-mid-flash.bin` (in same `2.3.1` migration ZIP) | `10,188,068` B | `afbdcd3000d2d9816ca4a895e4938923a75654eccb7ab807fffb3b9a54145524` | `0x00` x 32 (**NO `OEM_BOOT`!**) | `@0x00`=`'boot'`, `@0x20000`=`cr6c` | `0x1fa422` | No standard `FWx0` `R76` trailer | **NO — DO NOT USE FOR TFTP!** Blocked by `recovery_install.py` |

> [!WARNING]
> **Critical Differentiation (`R76` vs `L101`):** Do **NOT** extract or flash `intermediate-WR1500-L101-1.0.4-...-mid-flash.bin` via TFTP recovery on a router running the `R76` Cudy bootloader. `L101` contains a `'boot'` block starting at offset `0x0` and lacks `OEM_BOOT` at `0x1FC00`. `tools/wr1500-installer/recovery_install.py` explicitly rejects `sysupgrade.bin`, `initramfs-kernel.bin`, `mid-flash`/`l101` filenames, missing `OEM_BOOT`, and missing `R76` / `cudy,wr1500` identification.

---

## 3. Factory Backup Limitations (Before vs After Flashing OpenWrt)

1. **Before flashing OpenWrt:** Stock Cudy firmware (`1.x` / `2.3.x` web UI) does **NOT** expose raw `/dev/mtd*` block read access or SSH root shell without third-party exploit/UART intervention, OR an external SPI-NOR SOIC-8 flash programmer clip.
   - **Honest limitation:** If you do not open the enclosure to take an SPI-NOR hardware dump before flashing, **a full bit-for-bit backup of the original stock `firmware` partition cannot be obtained purely over Ethernet prior to flashing**.
   - What CAN and MUST be prepared before flashing: download & verify `WR1500-R76-2.3.14-20261125-184700-flash.bin` (`--stock-recovery --dry-run`) so a verified stock TFTP rollback binary is sitting locally on disk before you touch OpenWrt.
2. **Immediately after first OpenWrt boot (Mandatory Factory Calibration & Bootloader Backup):**
   Once OpenWrt boots cleanly on LAN (`192.168.1.1`), the `read-only` factory partitions (`u-boot`, `cfg`, `bdinfo`, `reserved`) and `cpuclk` remain untouched and **MUST be backed up off-device immediately** by partition **label** (never hardcode `/dev/mtd4`, because `denx,uimage` splits `firmware` into sub-partitions `kernel`/`rootfs`/`rootfs_data` and shifts higher `mtdN` indices!):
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
   Copy `/tmp/mtd_backup/*` off the router via `scp` immediately before doing any further configuration.
   > **Never mistake this post-flash `mtd` backup for a full backup of stock firmware:** `u-boot`, `cfg`, `bdinfo`, and `reserved` preserve your bootloader, MAC addresses, RF calibrations, and factory identity, whereas the stock `firmware` partition (`0x40000..0xfe0000`) has already been replaced by OpenWrt — returning to stock requires `WR1500-R76-2.3.14-...-flash.bin`.

---

## 4. Step-by-Step Rollback & Emergency TFTP Recovery

### Pre-flight Verification (Linux & Windows)
1. Validate the target image offline before connecting power:
   - **For OpenWrt recovery:**
     ```sh
     python3 tools/wr1500-installer/recovery_install.py <recovery.bin> --sha256sums sha256sums --profiles profiles.json --dry-run
     ```
   - **For Stock Cudy `2.3.14` rollback:**
     ```sh
     python3 tools/wr1500-installer/recovery_install.py WR1500-R76-2.3.14-20261125-184700-flash.bin \
       --stock-recovery --sha256 15244ec9efc444f2fd959221b3389ab3f78a27d039d4007fdb8ad7e6b5c7251d --dry-run
     ```

### Physical Wiring & Host Network Setup
- Disconnect Wi-Fi and any conflicting VPN/virtual adapters on the host PC.
- Connect an Ethernet cable directly between the host NIC and the router's **WAN** port (`eth` / blue WAN port — **NOT** LAN1–LAN3!).
- Configure a **static IPv4** on that Ethernet interface:
  - IP: `192.168.1.50` (subnet mask `255.255.255.0`, no gateway needed).

### Linux Rollback / Recovery
```sh
# Enter bootloader recovery: unplug router -> hold RESET -> plug in power -> hold RESET >5s until recovery LED blinks
# Optional openwrt return using shipped wrapper:
./tools/wr1500-installer/tftp.sh 192.168.1.6 --profiles profiles.json

# Or stock Cudy 2.3.14 rollback:
python3 tools/wr1500-installer/recovery_install.py /path/to/WR1500-R76-2.3.14-20261125-184700-flash.bin \
  192.168.1.6 --stock-recovery --sha256 15244ec9efc444f2fd959221b3389ab3f78a27d039d4007fdb8ad7e6b5c7251d
```

### Windows Rollback / Recovery
1. Temporarily allow Python UDP traffic in Windows Defender Firewall (or on Private/Domain link) for the local Ethernet adapter.
2. Unplug router power -> hold **RESET** -> insert power -> keep holding **RESET** for `> 5s` until bootloader enters TFTP listen mode (`192.168.1.6`).
3. Run:
   ```bat
   rem OpenWrt recovery using bundled archive:
   tools\wr1500-installer\tftp.bat 192.168.1.6

   rem Stock Cudy 2.3.14 rollback:
   py -3 tools\wr1500-installer\recovery_install.py WR1500-R76-2.3.14-20261125-184700-flash.bin 192.168.1.6 --stock-recovery --sha256 15244ec9efc444f2fd959221b3389ab3f78a27d039d4007fdb8ad7e6b5c7251d
   ```

### Power-Interruption Warning & Abort Criteria
- **Critical Timing:** TFTP completion means **only** that U-Boot received the image into DDR2 RAM. U-Boot then erases and flashes SPI-NOR (`0x40000..`) asynchronously over **2–4 minutes** without updating the PC client. **DO NOT unplug power** until the router reboots itself and settles.
- **Immediate Abort Before Transfer (`recovery_install.py` exits non-zero):**
  - Any SHA-256 mismatch, missing `OEM_BOOT`, non-`R76`/`cudy,wr1500` identity, `cvimg`/`uImage` CRC failure, or wrong subnet (`!= 192.168.1.x`). Do **NOT** pass `--allow-routed` or bypass checks on real hardware unless using a deliberately routed lab topology.
- **Post-TFTP / Serial Recovery:** If a flash write was interrupted by power loss while `u-boot` (`0x0..0x20000`) remained intact, holding RESET on power-on re-enters TFTP recovery (`192.168.1.6` via WAN). Only if `u-boot` itself were ever corrupted would an external SOIC-8 SPI programmer clip be required (OpenWrt marks `u-boot` `read-only` to prevent this).
