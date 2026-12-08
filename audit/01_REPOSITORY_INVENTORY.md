# 01. Инвентаризация репозитория (Repository Inventory)

## 1. Общие сведения о репозитории

- **Источник:** `https://github.com/tdrkDev/OpenWRT-WR1500/`
- **Локальный путь аудита:** `C:\programming\WR1500\OpenWRT-WR1500`
- **Корневая директория с файлами документации/релиза:** `C:\programming\WR1500` (файлы ветки `docs` + релизный `recovery.bin`)
- **Ветки удалённого репозитория:**
  - `docs` (ветка по умолчанию на GitHub: README, `release.sh`, `recovery_install.py`, `tftp.sh`, `tftp.bat`, изображения)
  - `main` (полное дерево исходного кода OpenWrt с кастомизациями проекта)
- **Исходный commit SHA ветки `main`:** `72e80657cd92c0a98a6c2664ac4745ff433b054f`
- **Рабочая ветка аудита:** `audit/firmware-hardening` (ответвлена от `72e80657cd92c0a98a6c2664ac4745ff433b054f`)
- **Базовый upstream-коммит OpenWrt:** `220866c5cf` (`bmips: fix iudma table match`, Wed Sep 23 12:18:33 2026 +0000), ревизия `r36593`
- **Количество собственных коммитов проекта поверх upstream:** 79 (`r36593+79-220866c5cf`), автор всех 79 коммитов: Roman Rikhter (`teledurak@gmail.com`)
- **Issues / Pull Requests на GitHub:** 0 (открытых и закрытых Issues/PR нет)

## 2. Теги, релизы и внешние артефакты

- **Теги и релизы:**
  1. `wr1500-2026.09.27-12.39-snapshot` (первый релиз)
  2. `wr1500-2026.09.28-17.40-snapshot` (актуальный `Latest` релиз, соответствует `main` @ `72e80657cd`)
- **Проверенный локальный образ [recovery.bin](file:///C:/programming/WR1500/recovery.bin):**
  - Размер: `11 206 715` байт (`0xab003b`)
  - SHA-256: `ab3c8edb617efdbcd36e1bd67ded4f802698b952939f1f08bda7053572db9b2c` (совпадает с `openwrt-wr1500-2026.09.28-17.40-snapshot-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin` из `sha256sums` релиза)
  - Структура: `0x00000..0x2FFFF` (192 KiB нулей с маркером `OEM_BOOT 00000000` на `0x1FC00`), `0x30000` — uImage (`0x27051956`), `0x30040` — Realtek `cs6c` + `rt-loader` + LZMA-ядро, `0x300000` — SquashFS (`hsqs`, block size 1024 KiB, XZ) + `fwtool` metadata.
- **Метаданные релиза (`release_artifacts/`):**
  - Ядро Linux: `6.18.52`, `vermagic`: `20664910df72dc5f8e0669ed0a1ae39c`
  - Архитектура пакетов: `mipsel_24kc`
  - Целевой профиль: `realtek/rtl8197f` / `cudy_wr1500` (`supported_devices`: `["cudy,wr1500", "R76"]`)
  - Репозиторий пакетов: `https://packages.tdrk.dev/wr1500-2026.09.28-17.40-snapshot/` (активны ветки `base`, `luci`, `packages`, `custom`, `targets/realtek/rtl8197f/packages`; `routing`, `telephony`, `video` возвращают 404 на `index.json`).
  - Фиды (`feeds.buildinfo`):
    - `packages`: `7f0f2d43acc004846be7208579dec79b4c109ee8`
    - `luci`: `0834d099439e4ba788b4c33c54616d8ee9df5c6e`
    - `routing`: `cc66db23430a923df3fe7941a097c5fd4040087b`
    - `telephony`: `2618106d5846a4a542fdf5809f0d3ed228ce439b`
    - `video`: `094bf58da6682f895255a35a84349a79dab4bf95`
    - `custom`: `src-link custom /home/tdrk/openwrt/stock/custom-feed` (локальный фид на машине разработчика, содержит `luci-theme-proton2025` `1.4.2-r1`, отсутствует в Git-репозитории).

## 3. Полная карта модифицированных и добавленных файлов (93 файла, +26676 / -54)

### 3.1. Платформа, ядро, DTS и загрузчик (`target/linux/`, `config/`, `scripts/`)
- `config/Config-kernel.in` — опция `KERNEL_BOOTPARAM_SOFTLOCKUP_PANIC`
- `target/linux/generic/config-6.18` — `# CONFIG_DETECT_HUNG_TASK_BLOCKER is not set`
- `target/linux/generic/files/drivers/net/phy/{rtl8366_smi.c,rtl8366_smi.h,rtl8367b.c}` — поддержка чипа `RTL8367RB-VC` (ID `0x0030`/`0x6642`) и фикс `debugfs`
- `target/linux/realtek/Makefile`, `modules.mk` — добавление subtarget `rtl8197f`, фикс зависимостей `kmod-hasivo-mcu-sensor`
- `target/linux/realtek/rtl8197f/{config-6.18,target.mk}` — конфигурация ядра 6.18 для RTL8197F (`24kc`, LE, non-coherent DMA, `HZ=250`, `PSTORE_PMSG`)
- `target/linux/realtek/rtl8197f/base-files/etc/board.d/{02_network,04_defaults}` — порты `lan1..lan3`/`wan`, MAC-адреса из `cfg`, отключение GRO на `phy0-ap0`/`phy1-ap0`, дефолты Wi-Fi из `bdinfo`
- `target/linux/realtek/dts/{rtl8197f.dtsi,rtl8197fh_cudy_wr1500.dts}` — описание SoC и платы Cudy WR1500 V1.0
- `target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/{rtl8197f_eth.c,rtl8197f_eth.h,rtl8197f_nat.c}` — драйвер Ethernet CPU-порта и движок аппаратного NAPT offload (3271 строка нового кода)
- `target/linux/realtek/files-6.18/drivers/pci/controller/pcie-realtek.c`, `drivers/phy/realtek/phy-rtk-pcie.c` — поддержка RTL8197F PCIe + мониторинг/panic при падении линка
- `target/linux/realtek/files-6.18/drivers/spi/spi-realtek-spic.c` — драйвер SPI-NOR контроллера SPIC (242 строки)
- `target/linux/realtek/files-6.18/drivers/watchdog/rtl819x_wdt.c` — драйвер аппаратного watchdog (177 строк)
- `target/linux/realtek/image/rtl8197f.mk`, `scripts/realtek-cvimg.py`, `target/linux/realtek/image/rt-loader/{Makefile,include/board.h,src/board.c,src/main.c}` — сборка `rt-loader`, `cs6c` заголовков и `recovery.bin`
- Патчи ядра `target/linux/realtek/patches-6.18/`:
  - `300-04-realtek-add-rtl8197f-platform-support.patch`
  - `300-05-realtek-rtl8197f-apply-the-CPU-clock-stored-in-flash.patch`
  - `308-tune-switch-4kec.patch`
  - `320-irqchip-realtek-rtl-add-rtl8197f-support.patch`
  - `321-gpio-realtek-otto-add-rtl8197f-support.patch`
  - `322-spi-add-realtek-spic-driver.patch`
  - `332-watchdog-add-Realtek-RTL819x-watchdog-driver.patch`
  - `712-net-phy-add-an-MDIO-SMBus-library.patch` (и `package/kernel/linux/modules/netdevices.mk`)
  - `719-net-ethernet-add-rtl8197f-ethernet.patch`
  - `725-net-dsa-realtek-rtl8365mb-add-RTL8367D-family-support.patch`
  - `726-net-dsa-realtek-rtl8365mb-keep-PVID-0-on-VLAN-unaware-ports.patch`
  - `727-net-dsa-realtek-rtl8365mb-key-VID-0-with-SVL-on-the-RTL8367D.patch`
  - `810`, `821`, `822` (обновления контекста/совместимости)

### 3.2. Wi-Fi драйверы и прошивки (`package/kernel/mac80211/`, `package/firmware/`)
- `package/kernel/mac80211/{Makefile,realtek.mk}` — пакеты `kmod-rtw88-8197g`, `kmod-rtw88-8197ge`, исключение `rtl8852ce-firmware` на `rtl8197f`
- `package/firmware/rtw8197g-firmware/` (`rtw8197g_fw.bin`, 60 368 байт, SHA-256 `247480a7...`)
- `package/firmware/rtw8832br-firmware/` (`rtw8832br_fw.bin`, 951 288 байт, SHA-256 `ef622499...`)
- `package/kernel/mac80211/patches/rtl/100-*` .. `109-*`, `120-*` .. `131-*` — форки/патчи `rtw89` (RTL8832BR, калибровка из DT, zero-copy RX/TX frag_list, DFS radar detection, AQL, flush_sta, non-coherent RX tag polling, лимит очереди 4 MiB, rate-limit логов, подавление зависаний TX/IRQ)
- `package/kernel/mac80211/patches/rtl/110-*` .. `116-*` — форки/патчи `rtw88` (поддержка встроенного SoC MAC `RTL8197G`, MAC из DT, IQK, DPK, zero-copy RX payload, вынос TX-дескрипторов из skb)
- `package/kernel/mac80211/patches/subsys/393-wifi-mac80211-make-the-power-save-buffer-limits-configurable.patch` — расширение и ограничение по памяти PS-буфера mac80211

### 3.3. Пользовательское пространство (`package/`)
- `package/base-files/files/lib/functions/uci-defaults.sh` — хранение `gro` как boolean в `board.json`
- `package/libs/libubox/{Makefile,patches/010-jshn-keep-key-names-when-loading-JSON.patch}` — сохранение имён ключей JSON в `jshn -r`
- `package/utils/cudy-bdinfo-read/` — утилита расшифровки DES-CBC раздела `bdinfo`
- `package/utils/luci-app-cpuclk/` — LuCI UI + `init.d/cpuclk` для разгона CPU (1050–1200 МГц)

### 3.4. Внерепозиторные/документационные файлы (`docs` ветка в `C:\programming\WR1500`)
- `README.md`, `README.ru.md`, `release.sh`, `recovery_install.py`, `tftp.sh`, `tftp.bat`, `cudy.png`, `cudy-ru.png`
- `AGENTS.md` в репозитории отсутствует.
