# 00. Итоговое резюме технического аудита (Executive Summary)

- **Проект:** `https://github.com/tdrkDev/OpenWRT-WR1500/`
- **Целевое устройство:** **Cudy WR1500 V1.0** (SoC Realtek RTL8197FH-VE5-CG, MIPS 24Kc 1 ядро 1 ГГц, 128 МБ DDR2, 16 МБ SPI-NOR, коммутатор RTL8367RB-VC, Wi-Fi 2.4G RTL8197G SoC, Wi-Fi 5G RTL8832BR).
- **Исходное состояние (`main`):** коммит `72e80657cd92c0a98a6c2664ac4745ff433b054f` — **79** кастомных коммитов поверх upstream OpenWrt `r36593` (`220866c5cf`, ядро **6.18.52**).
- **Ветка с исправлениями:** локальная ветка `audit/firmware-hardening` (в удалённый репозиторий изменения **не** отправлялись).

## Ключевые результаты исследования

Проведённый аудит показал, что проект представляет собой качественную инженерную работу по переносу нового SoC RTL8197F, внешнего коммутатора RTL8367RB-VC и радиомодуля RTL8832BR на современное ядро Linux 6.18. Однако в исходном состоянии (`72e80657cd`) присутствует ряд критических и серьёзных дефектов, препятствующих надёжной работе в режиме 24/7:

1. **CRITICAL (`rtw89` патч `128`, `WR-01`):** при таймауте ожидания `rx_tag_wait` драйвер 5 ГГц не сдвигал `bd_ring->wp` и оставлял устаревшую 0-ю кеш-линию RXBD, что на non-coherent MIPS 24Kc способно навсегда остановить приём (RX stall). **Исправлено.**
2. **HIGH (`mac80211` патч `393`, `WR-02`):** гонка без `sta->ps_lock` между `purge_old_ps_buffers()` и пробуждением клиента вызывала двойное вычитание и отрицательное переполнение счётчиков памяти PS-буфера. **Исправлено.**
3. **HIGH (`rtw88` патчи `110`, `114`, `WR-04`):** нелимитированный вывод ошибок DMA в UART (`38400` baud) мог замораживать CPU, аллокатор `rtw_pci_soc_rx_refill` тратил аварийный пул памяти без `__GFP_NOMEMALLOC`, а при сбое IRQ вызывалась неверная функция отрегистрации. **Исправлено.**
4. **MEDIUM–HIGH (`rtl8197f_eth.c`, `rtl8197f_nat.c`, `WR-05`, `WR-06`):** устранены OOB-чтения и целочисленные underflow в `tx_offload()`, отсутствие `skb_ensure_writable()` в `dsa_untag()`, отсутствие `synchronize_irq()` и риск RTNL-deadlock при двойном `napi_disable()`, смешение L3-зон с одинаковым MAC в `nat_netif_get()`, пропуск CVLAN/PPPoE и невыровненный ETH mangle в `rtl8197f_nat.c`. **Исправлено.**
5. **MEDIUM (`rtw89` `105`/`122`/`124`/`realtek.mk`, `SPIC`, `rt-loader`, `300-05`, `cpuclk`, `bdinfo`, `WR-07..10`):** исправлены порядок остановки workqueue, освобождение TX SKB, обновление HW DFS при смене региона, зависимость `rtw8832br-firmware`, усечение TX без адреса в `spi-realtek-spic.c`, защита от `count == 0` и барьеры кеша в `rt-loader`, барьеры/биты `HW_STRAP` в `300-05`, безопасность временных файлов и обработка ошибок в `init.d/cpuclk`, бинарный режим и `\r\n` в `cudy-bdinfo-read.c`. **Исправлено.**
6. **Архитектурные и конфигурационные риски (остаются открытыми под контроль владельца, `WR-03`, `WR-11..16`):**
   - Аппаратный outbound NAPT и `ROUTE_PROCESS_ARP` в ASIC RTL8197F допускают обход `firewall4` из LAN при коллизиях хеша или межподсетевом offload;
   - В релизной конфигурации `config.buildinfo` отключены `CC_STACKPROTECTOR` и `KALLSYMS`;
   - Патч `010-jshn` снимает фильтрацию ключей при `jshn -r`;
   - Параметр `pcie_realtek.panic_on_link_down=1` перезагружает роутер при сбое PCIe;
   - `luci-theme-proton2025` поставляется через внешний `custom` фид без рецепта в git.

## Верификация и готовность

- На текущем хосте Windows подтверждена корректность **148** `.patch` файлов (`0` ошибок hunk/смещений), синтаксис Python-скриптов, функциональный тест генератора заголовков `realtek-cvimg.py`, синтаксис 6 shell-скриптов (`sh -n`) и подлинность бинарного `recovery.bin` по SHA-256.
- **Ограничение:** полная компиляция OpenWrt / ядра 6.18.52 и запуск на физическом Cudy WR1500 V1.0 на данном Windows-хосте невозможны без Linux/Docker среды сборки и самого устройства.
- **Итоговый вердикт:** исходный `main` **не рекомендуется** для 24/7 без исправлений (`NO-GO`); ветка `audit/firmware-hardening` готова к сборке по [`18_BUILD_GUIDE.md`](18_BUILD_GUIDE.md) и полевому тестированию по [`17_HARDWARE_VALIDATION_PLAN.md`](17_HARDWARE_VALIDATION_PLAN.md).

## Навигация по документам аудита (`audit/`)

- [01_REPOSITORY_INVENTORY.md](01_REPOSITORY_INVENTORY.md) — инвентаризация веток, тегов, релизов и бинарников
- [02_ARCHITECTURE.md](02_ARCHITECTURE.md) — архитектура прошивки и подсистем
- [03_HARDWARE_ANALYSIS.md](03_HARDWARE_ANALYSIS.md) — анализ SoC RTL8197FH, 24Kc, кешей, DMA и флеша
- [04_UPSTREAM_DIFF.md](04_UPSTREAM_DIFF.md) — сравнение 79 коммитов с upstream OpenWrt `r36593`
- [05_THREAT_MODEL.md](05_THREAT_MODEL.md) — активы, границы доверия и матрица угроз
- [06_SECURITY_AUDIT.md](06_SECURITY_AUDIT.md) — аудит безопасности ядра и user space
- [07_KERNEL_AUDIT.md](07_KERNEL_AUDIT.md) — аудит ядра 6.18.52 и DTS
- [08_DRIVERS_AUDIT.md](08_DRIVERS_AUDIT.md) — аудит Wi-Fi (`rtw88`/`rtw89`/`mac80211`) и SPI NOR
- [09_NETWORK_AUDIT.md](09_NETWORK_AUDIT.md) — аудит `rtl8197f_eth`, `rtl8197f_nat` и DSA
- [10_PERFORMANCE_AUDIT.md](10_PERFORMANCE_AUDIT.md) — производительность, RAM и тепловые ограничения
- [11_SUPPLY_CHAIN_AUDIT.md](11_SUPPLY_CHAIN_AUDIT.md) — аудит `packages.tdrk.dev`, CI и подписей
- [12_FLASH_AND_RECOVERY_AUDIT.md](12_FLASH_AND_RECOVERY_AUDIT.md) — разметка флеша, `rt-loader`, `sysupgrade`, recovery
- [13_FINDINGS.md](13_FINDINGS.md) — сводный реестр подтверждённых и опровергнутых находок
- [14_REMEDIATION_PLAN.md](14_REMEDIATION_PLAN.md) — план доработок P1/P2
- [15_IMPLEMENTED_FIXES.md](15_IMPLEMENTED_FIXES.md) — описание 7 коммитов на `audit/firmware-hardening`
- [16_TEST_RESULTS.md](16_TEST_RESULTS.md) — отчёт о проверках и блокерах среды
- [17_HARDWARE_VALIDATION_PLAN.md](17_HARDWARE_VALIDATION_PLAN.md) — чеклист тестирования на реальном WR1500
- [18_BUILD_GUIDE.md](18_BUILD_GUIDE.md) — пошаговое руководство по воспроизводимой сборке
- [19_RELEASE_READINESS.md](19_RELEASE_READINESS.md) — заключение о готовности к релизу
- [20_REMAINING_RISKS.md](20_REMAINING_RISKS.md) — реестр оставшихся рисков
- [PROGRESS.md](PROGRESS.md) — статус выполнения всех этапов аудита
