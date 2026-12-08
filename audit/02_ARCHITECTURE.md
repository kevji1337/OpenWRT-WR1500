# 02. Архитектура прошивки (OpenWRT-WR1500)

## 1. Общая структурная схема

```
                 +-----------------------------------------------+
                 |        User Space (OpenWrt Snapshot r36593)    |
                 |  LuCI (uhttpd+rpcd+ucode), netifd, firewall4, |
                 |  dnsmasq, odhcpd, dropbear, apk-mbedtls,      |
                 |  smartdns, pbr, wireguard, sqm, collectd,     |
                 |  cudy-bdinfo-read, luci-app-cpuclk            |
                 +-----------------------+-----------------------+
                                         | netlink / nl80211 / nf_flowtable / sysfs / mtd
                 +-----------------------v-----------------------+
                 |           Linux Kernel 6.18.52 (MIPS32r2 LE)  |
                 |  mac80211 (ps_buffer 393) + cfg80211 + DSA    |
                 +------+----------------+---------------+-------+
                        |                |               |
         +--------------v--+    +--------v-------+   +---v---------------+
         | rtw88 (8197ge)  |    | rtw89 (8852ce) |   | rtl8197f_eth      |
         | SoC WLAN MAC    |    | PCIe Wi-Fi 6   |   | + rtl8197f_nat    |
         | (RTL8197G 2.4G) |    | (RTL8832BR 5G) |   | (SWCORE NAPT)     |
         +--------+--------+    +--------+-------+   +---+--------+------+
                  | SoC bus              | PCIe          | RGMII  | SMI (GPIO)
                  |                      |               |        |
         +--------v--------+    +--------v-------+   +---v--------v------+
         | RTL8197FH SoC   |    | RTL8832BR(E)   |   | RTL8367RB-VC      |
         | (eFuse 0x780)   |    | (cfg cal nvmem)|   | (rtl8365mb DSA)   |
         +-----------------+    +----------------+   | lan1 lan2 lan3 wan|
                                                     +-------------------+
```

## 2. Цепочка загрузки и восстановления

1. **Realtek Boot Code (`0x000000..0x020000`, RO):**
   - Выполняет раннюю инициализацию DDR2, CPU PLL (1000 МГц), SPIC, switch core.
   - При удержании кнопки RESET (>5 с) переходит в режим TFTP Recovery (`192.168.1.6` на порту WAN), принимает `recovery.bin` с маркером `OEM_BOOT 00000000` на `0x1FC00` и footer `fwtool`, прошивает флеш начиная с `0x40000`.
   - При обычной загрузке ищет заголовок `cs6c` (после 64-байтного `uImage`) начиная с `0x40000`, проверяет BE16 сумму, копирует payload в `0x80a00000` и прыгает туда.
2. **`rt-loader` (`target/linux/realtek/image/rt-loader`):**
   - `board_init()` останавливает watchdog (`WDTCNR`) и NIC DMA (`NIC_CPUICR`, `NIC_CPUIIMR`).
   - Переносит себя с LZMA-сжатым ядром+DTB в конец 128 MiB RAM (выше `ramoops@7000000`), распаковывает ядро в `0x80100000` и передаёт управление.
3. **Ранняя инициализация ядра (`300-04`, `300-05`):**
   - `realtek_prom_init()` -> `rtl8197f_apply_early_quirks()`: отключает watchdog, маршрутизирует CP0 таймер (input 47) на CPU IRQ 7, настраивает early_printk (`uart0`, 38400 8N1).
   - `realtek_measure_hpt_freq()` -> `rtl8197f_set_cpu_clock()`: читает `cpuclk` (`0xff0000`) через SPIC FIFO (`CLKS` + `sel` + `~sel`). Если `12 <= sel <= 15` (1050–1200 МГц) и не зажата кнопка WPS (`gpio1 2`), переключает VCO-диапазон `PLL1` и `HW_STRAP` с ожиданием (`wait`) прерывания clock generator (IRQ 27).
4. **Инициализация подсистем и user space:**
   - `ramoops` (`0x7000000`, 160 KiB) монтируется в `/sys/fs/pstore` для сохранения логов при panic / watchdog reset.
   - `rtl819x_wdt` регистрирует `/dev/watchdog` (33.55 с), `procd` периодически сбрасывает таймер; `softlockup_panic=1` вызывает panic -> перезагрузку.
   - `S19cpuclk` синхронизирует UCI `/etc/config/cpuclk` с разделом `cpuclk` (при WPS failsafe сбрасывает UCI в `1000`).
   - `board.d/02_network` настраивает `lan1..lan3` (bridge `br-lan`), `wan`, MAC-адреса из `cfg@0x7`, отключает GRO на `phy0-ap0` и `phy1-ap0`.
   - `board.d/04_defaults` расшифровывает `bdinfo` через `cudy-bdinfo-read` и выставляет заводские SSID, `sae-mixed` пароль и `country`.

## 3. Сетевой путь и тракт данных

- **Проводной LAN ↔ WAN (без Flow Offloading):**
  - Внешний коммутатор `RTL8367RB-VC` (управляется DSA-драйвером `rtl8365mb`) добавляет 4-байтный CPU tag (`rtl8_4`) и отправляет кадры через RGMII на порт 0 встроенного switch core SoC.
  - Switch core SoC в `router mode` снимает CPU tag, помещает source port (`SPA`) в RX-дескриптор DMA, `rtl8197f_eth` передаёт пакет в ядро с `METADATA_HW_PORT_MUX` для DSA.
- **Проводной LAN ↔ WAN (с Hardware Flow Offloading):**
  - `firewall4` (`nftables`) создаёт `flowtable` с `flags offload` на DSA user-портах (`lan1..lan3`, `wan`).
  - `rtl8197f_eth_setup_tc()` передаёт `TC_SETUP_FT` в `rtl8197f_nat.c`.
  - `rtl8197f_nat.c` программирует таблицы switch core SoC (`NETIF`, `VLAN`, `EXTIP`, `L2`, `ARP`, `ROUTE`, `NH`, `NAPT`), переключая `PVID` активных портов на `NAT_VID(netif)`. Ускоряется только **routed IPv4 TCP/UDP** без VLAN и PPPoE (outbound UDP по умолчанию отключён до записи в debugfs `udp_outbound`).
- **Wi-Fi ↔ LAN/WAN:**
  - Трафик 2.4 ГГц (`rtw88_8197ge`) и 5 ГГц (`rtw89_8852ce`) всегда проходит через `mac80211`, сетевой стек Linux и CPU (аппаратный NAPT offload на Wi-Fi не распространяется).
