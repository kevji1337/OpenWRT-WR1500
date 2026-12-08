# 03. Анализ аппаратной платформы (Cudy WR1500 V1.0)

## 1. Идентифицированные компоненты платы (перепроверено по DTS, драйверам и внешним техническим источникам)

| Компонент | Модель / Значение | Подтверждение |
|---|---|---|
| **Устройство** | Cudy WR1500 V1.0 (board ID `cudy,wr1500`, `R76` — не AX1500!) | `rtl8197fh_cudy_wr1500.dts`, `rtl8197f.mk`, внешние базы (TechInfoDepot) |
| **SoC** | Realtek RTL8197FH-VE5-CG (28 нм, `BOND_OPTION` = `0x4..0x6` -> `H`, `REVR` = `0x8197fxxx`) | `rtl8197f.dtsi`, `300-04`, Realtek specs |
| **CPU** | Одноядерный MIPS 24Kc (`CONFIG_CPU_MIPS32_R2`, Little Endian, 1.0 ГГц штатно; I-cache 64 KiB / D-cache 32 KiB, 32 B cache line, `CONFIG_MIPS_L1_CACHE_SHIFT=5`) | `rtl8197f/config-6.18`, `rtl8197f.dtsi`, Realtek specs |
| **RAM** | 128 MiB DDR2 (`0x0..0x8000000`), интегрированный 16-битный DDR2-533 контроллер (`BOND_OPTION & 0xf` == `0x5` или `0xb`) | `rtl8197fh_cudy_wr1500.dts`, `rt-loader/src/board.c` |
| **Flash** | 16 MiB SPI-NOR (`XM25QH128DHIQ`), контроллер Realtek SPIC (DesignWare SSI производный), 64-байтный FIFO, single-I/O read `0x03` без dummy cycles | `spi-realtek-spic.c`, `rtl8197fh_cudy_wr1500.dts` |
| **Ethernet коммутатор** | Realtek RTL8367RB-VC (`family D`, chip ID `0x0030`, chip num `0x6642`), подключён к порту 0 (RGMII) SoC + SMI (`mdc=gpio1 24`, `mdio=gpio1 23`) | `rtl8367b.c`, `725-rtl8365mb`, `rtl8197fh_cudy_wr1500.dts` |
| **Порты Ethernet** | `port@3`=`lan1`, `port@0`=`lan2`, `port@1`=`lan3`, `port@2`=`wan`, `port@7`=CPU RGMII (`rx-delay 600ps`, `tx-delay 0ps`, 1G FD) | `rtl8197fh_cudy_wr1500.dts` |
| **Wi-Fi 2.4 GHz** | Встроенный в SoC WLAN MAC (`RTL8197G`, `0x18640000`, `intc` IRQ 29, 802.11b/g/n 2T2R, до 300 Мбит/с), eFuse в SoC (`0x18000780`) | `rtl8197f.dtsi`, `110/112-wifi-rtw88` |
| **Wi-Fi 5 GHz** | Внешний чип RTL8832BR(E) на шине PCIe 1.1 Gen1 (`pci10ec,b832`, 802.11ax 2T2R, макс. ширина канала 80 МГц), калибровки в разделе `cfg` | `rtl8197fh_cudy_wr1500.dts`, `100/101-wifi-rtw89` |
| **UART / консоль** | UART0 (`0x18147000`, `100 MHz`, IRQ 9, `38400 8N1`), джамперы R26/R27 на плате | `rtl8197f.dtsi`, `README.md` |
| **Периферия GPIO** | `led_status_red` (`gpio1 1`), `led_status_blue` (`gpio1 25`), `key_wps` (`gpio1 2`, active low), `reset` (`gpio1 22`, active low) | `rtl8197fh_cudy_wr1500.dts` |

## 2. Критические аппаратные ограничения и особенности архитектуры

1. **Одноядерный CPU MIPS 24Kc без аппаратного SMP/SMT:**
   - Вся нагрузка маршрутизации, NAT (без HW offload), Wi-Fi softmac (`mac80211`), шифрования (WireGuard, WPA3/CCMP) и веб-интерфейса (LuCI/collectd) конкурирует за единственное ядро.
   - При скорости WAN ≥ 400–500 Мбит/с софтверный NAT и Wi-Fi трафик упираются в CPU; для проводного LAN↔WAN критичен Hardware Flow Offloading (`rtl8197f_nat.c`), а для Wi-Fi 5 ГГц — zero-copy RX (`103`), `TX_FRAG_LIST` (`104`) и вынос TX-дескрипторов в `rtw88` (`115`).
2. **Некогерентный DMA (`CONFIG_DMA_NONCOHERENT=y`, `CONFIG_DMA_NEED_SYNC=y`):**
   - MIPS 24Kc не поддерживает аппаратную когерентность кэшей между CPU D-cache (32 KiB, строка 32 байта) и DMA-мастерами (NIC, RTL8197G, PCIe RTL8832BR).
   - На данном CPU `dma_sync_for_cpu(..., DMA_FROM_DEVICE)` для префетча отсутствует (no-op): корректность целиком зависит от того, чтобы CPU **не читал** кэш-линию буфера до завершения DMA и выполнял инвалидацию кэша *перед* передачей буфера устройству и *повторно* перед retry-чтением RX-тега (`128`), либо использовал uncached KSEG1 (`dma_alloc_coherent`) для дескрипторных колец.
3. **Требования выравнивания (Alignment Requirements):**
   - MIPS 24Kc не поддерживает невыровненные 32/64-битные доступы в железе: они вызывают Address Error exception и медленную эмуляцию в ядре. Для сетевых буферов критичен `NET_IP_ALIGN = 2` (или `rx_frag` копирование заголовка в `114`) и выравнивание `hci_priv[] __aligned(8)` (`120`).
4. **Особенности шины PCIe и консольного UART:**
   - **PCIe bus stall:** При обращении MMIO к PCIe-устройству (RTL8832BR), когда PCIe-линк упал или устройство обесточено, хост-контроллер RTL8197F **намертво вешает шину SoC** (без bus error/timeout IRQ). Поэтому критично не допускать MMIO в `rtw89` после `rtw89_core_stop` (`122`) и мониторить LTSSM (`pcie-realtek.c`).
   - **UART 38400 baud блокировка:** Вывод строк ядра в последовательную консоль (без DMA/с низким baudrate) удерживает прерывания / задерживает пересылку на ~20–30 мс на каждую строку (`124`, `131`, `README.md`). Любой нелимитированный `pr_warn`/`rtw_warn` в data path вызывает каскадные дропы пакетов и риск softlockup.
5. **Ограниченный объём RAM (128 MiB DDR2) и Flash (16 MiB SPI-NOR):**
   - После ядра, Page Pool/DMA колец Ethernet (`1024 * 2 KiB` RX + `256` TX), `rtw88` (`256 * 8 KiB` order-1 буферы), `rtw89` (order-2 `16 KiB` страницы RX + до 4 MiB TXQ + до 2 MiB `ps_buffer`), `ramoops` (160 KiB) и `tmpfs`/LuCI/collectd/smartdns остаётся ~20–30 MiB свободной памяти.
   - Высокопорядковые `GFP_ATOMIC` аллокации (`order=2` = 16 KiB в `rtw89` и `order=1` = 8 KiB в `rtw88`) крайне чувствительны к фрагментации памяти под длительной нагрузкой.
   - Flash 16 MiB не имеет wear-leveling на уровне контроллера NOR; частая перезапись `cpuclk` или `overlay`/RRD-логов в JFFS2/overlay ускоряет износ сектора.
6. **Температурный профиль:**
   - На SoC RTL8197FH, switch RTL8367RB-VC и Wi-Fi RTL8832BR штатно могут отсутствовать радиаторы, при этом ни один из трёх чипов на WR1500 не экспортирует калиброванный датчик температуры в пользовательский `hwmon` (`330-add-realtek-thernal-driver.patch` не включён в `rtl8197f/config-6.18`, хотя у `rtw89` есть внутренний thermal tracking для DPK). Температурная стабильность при разгоне (1.0 -> 1.2 ГГц) и нагрузке без аппаратных замеров остаётся **неверифицированной**.

## 3. Разметка SPI-NOR Flash и ограничения загрузчика

- **Загрузчик:** Проприетарный Realtek boot code (v3.4.13) в разделе `u-boot` (`0x000000..0x020000`).
- **TFTP Recovery:** Запускается удержанием кнопки RESET при включении до красно-синего LED (>5 с). Слушает `192.168.1.6:69` на порту **WAN**, принимает файл `recovery.bin` с маркером `OEM_BOOT` на `0x1FC00` и footer-метаданными, записывает флеш **начиная с `0x40000`** (после отбрасывания первых 192 KiB `0x30000`? — см. аудит `12_FLASH_AND_RECOVERY_AUDIT.md`, где проверяется сопоставление смещений), оставляя `u-boot`, `cfg` и `bdinfo` нетронутыми.
- **Поиск ядра при загрузке:** Boot code ищет `cs6c` (`realtek-cvimg`) заголовок, начиная с `0x40000` (со смещением на 64-байтный заголовок `uImage`), копирует payload (`rt-loader` + LZMA-ядро+DTB) в `0x80a00000` и передаёт управление. `rt-loader` переносит себя в конец 128 MiB RAM (выше `ramoops@7000000`) и распаковывает ядро в `0x80100000`.
- **Защищённые разделы:** `u-boot` (`0x0..0x20000`), `cfg` (`0x20000..0x30000`), `bdinfo` (`0x30000..0x40000`) и `reserved` (`0xfe0000..0xff0000`) помечены как `read-only` в DTS. `firmware` занимает `0x40000..0xfe0000` (`15.625 MiB` = `16000 KiB`), `cpuclk` — `0xff0000..0x1000000` (`64 KiB`).
