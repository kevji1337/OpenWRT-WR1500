# 04. Анализ отличий от upstream

## 1. Базовая точка ответвления

- **Upstream OpenWrt commit:** `220866c5cf` (`bmips: fix iudma table match`, 2026-09-23, `r36593`).
- **Дельта проекта (`220866c5cf..72e80657cd`):** ровно 79 коммитов (всё авторство: Roman Rikhter), затрагивающих 93 файла.
- **Версия ядра:** `6.18.52` (upstream OpenWrt testing/snapshot kernel на момент ответвления).
- **Версия backports mac80211:** `7.2` (`PKG_RELEASE` увеличен с `3` до `5`).

## 2. Сводка изменений по подсистемам

| Компонент | Upstream база | Отличия в проекте | Классификация |
|---|---|---|---|
| **OpenWrt target `realtek`** | Нет subtarget `rtl8197f` | Добавлен subtarget `rtl8197f`, `rtl8197f.mk`, `rt-loader` поддержка LE `rtl8197f`, `realtek-cvimg.py`, `board.d/{02_network,04_defaults}`, `308-tune-switch-4kec.patch` | Новый порт платформы |
| **Linux Kernel (архитектура)** | Generic Realtek MIPS BE (`rtl838x`/`839x`/`93xx`) | `300-04` (RTL8197F LE SoC, IRQ7 CP0 timer, early printk), `300-05` (flash CPU overclock + WPS failsafe), `320` (intc linear IRR), `321` (GPIO reversed), `Config-kernel.in` (`SOFTLOCKUP_PANIC`), `generic/config-6.18` (`DETECT_HUNG_TASK_BLOCKER`) | Новый SoC + локальные расширения |
| **SPI-NOR & Watchdog** | Нет драйверов RTL8197F | Новые драйверы `spi-realtek-spic.c` (`322`) и `rtl819x_wdt.c` (`332`) | Новые драйверы |
| **PCIe / PHY** | Базовые `pcie-realtek.c` и `phy-rtk-pcie.c` для RTL9607C | Добавлен `rtl8197f-pcie`, syscon PERST#, polling LTSSM раз в 1 с с `panic()` при падении линка | Модификация + workaround стабильности |
| **Ethernet & HW NAT** | Нет драйвера RTL8197F | Полностью новые `rtl8197f_eth.c`, `rtl8197f_eth.h`, `rtl8197f_nat.c` (`719`) | Новый драйвер + offload |
| **DSA `rtl8365mb` / `rtl8367b`** | Поддержка RTL8367S/C в `rtl8365mb`, без RTL8367D; `rtl8367b.c` в generic | `725` (поддержка RTL8367D / RTL8367RB-VC), `726` (PVID 0 для VLAN-unaware портов, `Fixes: 9da2c8672f77`), `727` (SVL для VID 0 на RTL8367D); в `rtl8367b.c` добавлен RTL8367RB-VC (`0x0030`/`0x6642`) | Серьёзные доработки + исправления багов DSA |
| **`rtw88` (2.4 ГГц)** | PCI/USB/SDIO драйвер без RTL8197G SoC | `110` (SoC platform bus glue + меньше RX-буферов), `111` (MAC из DT), `112` (RTL8197G 7662 строки), `113` (IQK), `114` (zero-copy RX payload), `115` (вынос TX-дескрипторов из skb), `116` (DPK) | Крупный форк/порт драйвера |
| **`rtw89` (5 ГГц)** | Upstream `rtw8852c`, без RTL8832BR, без RX zero-copy/frag_list/AQL | `100` (RTL8832BR без 160 МГц), `101` (DT calibration/freq-limit), `102` (RF cal), `103` (zero-copy RX), `104` (TX frag_list), `105` (DFS radar для 8832BR), `106`–`109` (low-latency TX, flush_sta, AQL), `120`–`131` (align, 4 MiB txq limit, workqueue stop, `__GFP_NOMEMALLOC`, ratelimits, irq fix, RPP fixes, non-coherent RX tag polling, TX stall monitor) | Глубокий форк и оптимизация под non-coherent 1-core MIPS |
| **`mac80211`** | Лимиты PS-буфера: 64/AC, 512 total | `393` (256/AC, 1024 total, 2 MiB bytes limit, debugfs `ps_buffer`) | Локальная модификация core |
| **`libubox` / `base-files`** | `jshn -r` заменяет спецсимволы в ключах на `_`; `uci-defaults` строковый GRO | `010-jshn-keep-key-names-when-loading-JSON.patch`, `uci-defaults.sh` boolean `gro` (чтобы сохранить `phy0-ap0` ключ в `board.json`) | Изменение поведения `jshn` (имеет последствия безопасности) |
| **LuCI / `netifd` / `firewall4`** | Upstream `r36593` / фиды `2026-09` | Непосредственно в дереве не модифицировались; добавлены `cudy-bdinfo-read` и `luci-app-cpuclk`, плюс внешний `luci-theme-proton2025` | Без патчей ядра LuCI/netifd/fw4 |
| **Фикс сборки `realtek` (upstream bugs)** | Сломанная сборка `kmod-hasivo-mcu-sensor` и `kmod-sfp` | `0bc2a5ca5a` (+`kmod-hwmon-core`), `818a8762d8` (+`mdio-smbus.ko` в `netdevices.mk`), `rtl8366_smi.c` debugfs build fix | Небольшие фиксы upstream |

## 3. Ключевые наблюдения по сравнению с upstream

1. **Позитивные инженерные находки:**
   - Патч `726` (`rtl8365mb: keep PVID 0 on VLAN-unaware ports`) решает реальный баг upstream `rtl8365mb` (несоответствие VID 1 при learning vs VID 0 у DSA FDB, вызывающее флуд трафика на все LAN-порты при передаче LAN -> Wi-Fi). Патч `727` корректно адаптирует его под особенности `RTL8367D` (SVL в FID 0).
   - Устранены реальные проблемы работы некогерентного MIPS 24Kc с PCIe DMA (`120` выравнивание, `125` уровень IRQ, `126` и `127` битые/устаревшие release reports) и serial-console lockup (`124`, `131`).
2. **Риски и регрессии относительно upstream:**
   - `010-jshn-keep-key-names-when-loading-JSON.patch` меняет контракт `jshn -r` (ранее гарантировавшего `[a-zA-Z0-9_]` в ключах). Хотя сам патч экранирует `'`, вызывающие shell-скрипты могут не ожидать дефисов/пробелов/спецсимволов в ключах.
   - В `101` (`rtw89` DT) при выключении band через `ieee80211-freq-limit` обнуляется указатель `wiphy->bands[band]`, но не освобождается память от `rtw89_core_sband_dup()`, и игнорируется `-EPROBE_DEFER`.
   - В `128` (`rtw89` RX tag) удаление продвижения `wp` на ветке `err_sync_device` в RXQ создаёт критический риск зависания RX-кольца.
   - В `393` (`mac80211` PS buffer) добавлен безлоковый доступ к счётчикам байтов при `purge_old_ps_buffers()`, что приводит к гонке с `ieee80211_sta_ps_deliver_wakeup()`.
   - В `config.buildinfo` отключены `KERNEL_STACKPROTECTOR` и `KERNEL_KALLSYMS`, что снижает защищённость и диагностируемость по сравнению с дефолтным OpenWrt `realtek`.
