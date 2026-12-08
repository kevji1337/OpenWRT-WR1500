# 13. Сводный реестр находок аудита (Findings)

Ниже перечислены все подтверждённые проблемы и опровергнутые гипотезы по итогам аудита исходного кода (базовый commit `72e80657cd92c0a98a6c2664ac4745ff433b054f`).

## Матрица критичности

| ID | Компонент / Файл | Краткое описание | Severity | Статус |
|---|---|---|---|---|
| **WR-01** | `package/kernel/mac80211/patches/rtl/128-*.patch` | При таймауте `rx_tag_wait` в RXQ `err_sync_device` не сдвигает `bd_ring->wp`, вызывая постоянный stall 5 ГГц RX; устаревшая 0-я кеш-линия при повторном NAPI poll; задержка в цикле до 100 итераций | **CRITICAL** | **ИСПРАВЛЕНО** (`39dbc8a2d2`, `f909b6092f`) |
| **WR-02** | `package/kernel/mac80211/patches/subsys/393-*.patch` | Гонка без `sta->ps_lock` в `purge_old_ps_buffers()` с `ieee80211_sta_ps_deliver_wakeup()` ведёт к двойному вычитанию и уходу `ps_tx_buf_bytes` / `ps_buf.bytes` в минус; неатомарные счётчики `dropped`/`purged`/`expired` | **HIGH** | **ИСПРАВЛЕНО** (`89354dbd49`) |
| **WR-03** | `target/linux/realtek/files-6.18/.../rtl8197f_nat.c` | Аппаратный outbound NAPT не проверяет remote IP/port (4-way hash 1/256) + `ROUTE_PROCESS_ARP` позволяет межподсетевой роутинг и обход `firewall4` / `conntrack` из LAN | **HIGH** | Архитектурное ограничение ASIC (документировано в `14_REMEDIATION_PLAN.md`) |
| **WR-04** | `package/kernel/mac80211/patches/rtl/{110,114}-*.patch` | Нелимитированный `rtw_warn()` при таймауте DMA на `rtw88` (риск блокировки 1-ядерного CPU из-за UART 38400); `rtw_unregister_hw()` не вызывался при сбое IRQ; `rtw_pci_soc_rx_refill()` аллоцировал order-1 страницы без `__GFP_NOMEMALLOC` | **HIGH** | **ИСПРАВЛЕНО** (`b400f27378`, `f909b6092f`) |
| **WR-05** | `target/linux/realtek/files-6.18/.../rtl8197f_nat.c` | `nat_netif_get()` ключуется только по MAC (слияние VLAN при одинаковых MAC); не отклонялись `FLOW_DISSECTOR_KEY_PPPOE` и `FLOW_DISSECTOR_KEY_CVLAN`; не проверялось выравнивание `offset & 3` в `ETH` mangle | **MEDIUM–HIGH** | **ИСПРАВЛЕНО** (`2bc5b4bacf`) |
| **WR-06** | `target/linux/realtek/files-6.18/.../rtl8197f_eth.c` | OOB-чтения и знаковый underflow `skb_checksum_start_offset`/`th->doff` в `tx_offload()`; нет `skb_ensure_writable()` в `dsa_untag()`; нет `synchronize_irq()` в `stop()`; возможный двойной `napi_disable()` deadlock при ошибке рестарта | **MEDIUM** | **ИСПРАВЛЕНО** (`b96e828b65`) |
| **WR-07** | `package/kernel/mac80211/patches/rtl/{105,122,124}-*.patch`, `realtek.mk` | Обратный порядок отмены `txq_work`/`txq_reinvoke_work` в `122`; `dev_kfree_skb_any` вместо `ieee80211_free_txskb` для `roc_queue` в `124`; неучёт `rpt_en`/HW при динамической смене региона DFS в `105`; отсутствие зависимости `rtw8832br-firmware` для `rtl8197f` в `realtek.mk` | **MEDIUM** | **ИСПРАВЛЕНО** (`39dbc8a2d2`, `f909b6092f`) |
| **WR-08** | `target/linux/realtek/files-6.18/.../spi-realtek-spic.c`, `rt-loader/src/memory.c` | `realtek_spic_adjust_op_size()` разрешал 32 байта вместо 3 при TX без адреса; `flush_cache(0)` переполнял границу цикла и не содержал `sync; ehb` | **MEDIUM** | **ИСПРАВЛЕНО** (`c918be0134`) |
| **WR-09** | `300-05-*.patch`, `luci-app-cpuclk/root/etc/init.d/cpuclk` | Чтение GPIO без сброса posted-записи и отсутствие `sync` перед `wait`, неучёт `BIT(14)` / делителя `HW_STRAP`; в `init.d/cpuclk` `/tmp/cpuclk.rec`, нет проверки диапазона `12..15` в `stored_clock` и игнорирование ошибок `mtd` | **MEDIUM** | **ИСПРАВЛЕНО** (`c918be0134`) |
| **WR-10** | `package/utils/cudy-bdinfo-read/src/cudy-bdinfo-read.c` | Текстовый режим `fopen("r")`, отказ при `BDINFO_END` в начале строки и чувствительность к `\r\n` | **LOW** | **ИСПРАВЛЕНО** (`c918be0134`) |
| **WR-11** | `release_artifacts/config.buildinfo` | Отключены `CONFIG_KERNEL_CC_STACKPROTECTOR` и `CONFIG_KERNEL_KALLSYMS` | **MEDIUM** | Открыто (требует решения по конфигу сборки, см. `14_REMEDIATION_PLAN.md`) |
| **WR-12** | `package/libs/libubox/patches/010-jshn-*.patch` | Снята фильтрация спецсимволов в ключах JSON (`jshn -r`), расширяя риск shell-инъекции при разборе недоверенного JSON | **MEDIUM** | Открыто (требует оценки совместимости `board.json` / узкого whitelist) |
| **WR-13** | `pcie-realtek.c` | `panic_on_link_down=1` по умолчанию роняет весь роутер при 3-сек. сбое линка 5 ГГц | **MEDIUM** | Открыто (требует аппаратной проверки сценария сбоя PCIe) |
| **WR-14** | `feeds.buildinfo` / `packages.tdrk.dev` | Кастомный фид (`luci-theme-proton2025`) собран из локального пути `/home/tdrk/...` и отсутствует в git; сторонний бинарный репозиторий | **MEDIUM** | Документировано в `11_SUPPLY_CHAIN_AUDIT.md` |
| **WR-15** | `package/kernel/mac80211/patches/subsys/393-*.patch` | `purge_old_ps_buffers()` чистит не более 1 кадра на STA за цикл и не чистит `bc_buf` (наследие upstream mac80211) | **LOW–MEDIUM** | Документировано в `20_REMAINING_RISKS.md` |
| **WR-16** | `recovery_install.py` (`docs`) | Разночтение LAN vs WAN в подсказке, дубликаты ACK в `tftp_put()` и отсутствие проверки лимита 16000 КБ | **LOW** | Оставлено в исходной ветке `docs`, документировано в `12_FLASH_AND_RECOVERY_AUDIT.md` |

## Опровергнутые гипотезы
- **FP-01 (`rtl8197f_nat.c` `flow_block_cb_remove`):** двойное удаление из списка не подтверждено (`block_cb->list` в ядре vs `block_cb->driver_list` в драйвере).
- **FP-02 (`rtl8197f_nat.c` `flow_offload_eth_src` mask):** маска `0xffff` на little-endian MIPS соответствует поведению ядра для Ethernet MAC.
- **FP-03 (`custom/packages.adb` телеметрия):** пакет `luci-theme-proton2025` проверен; вредоносной логики не выявлено.
