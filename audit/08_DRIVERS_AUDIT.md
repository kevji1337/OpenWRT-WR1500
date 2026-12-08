# 08. Аудит драйверов (Wi-Fi и SPI Flash)

## 1. Аудит Wi-Fi драйверов (`rtw89`, `rtw88`, `mac80211`)

Рассмотрена вся цепочка кастомных патчей проекта: `package/kernel/mac80211/realtek.mk`, `patches/subsys/393-*.patch`, и `patches/rtl/100..131`.

### 1.1. `rtw89` (RTL8832BR 5 ГГц, патч `128`): критическое зависание RX-кольца и промах кеша D-cache

- **Уязвимый/дефектный участок:** `128-wifi-rtw89-pci-wait-for-the-RX-tag-on-non-coherent-hosts.patch` (`drivers/net/wireless/realtek/rtw89/pci.c`).
- **Подтверждённые механизмы отказа:**
  1. **Постоянная остановка (stall) RX-кольца RXQ:** при срабатывании таймаута `rtw89_pci_rx_tag_wait()` возвращал `false` и переходил на `goto err_sync_device`, который возвращал `0` в `rtw89_pci_rxbd_deliver()` **без увеличения `bd_ring->wp`**. Так как патч `128` ранее удалил `rtw89_pci_rxbd_increase(rx_ring, cnt)` из ветки `if (!rx_cnt) break;`, следующий цикл `napi_poll` повторно застревал на том же индексе `bd_ring->wp` навсегда. При многосегментном кадре также утекал/застревал `rx_ring->diliver_skb`.
  2. **Устаревшая кеш-линия 0 на последующих poll-циклах (`DMA_NONCOHERENT`):** на MIPS 24Kc без prefetch `dma_sync_single_for_cpu(DMA_FROM_DEVICE)` является no-op, поэтому при повторном заходе NAPI на тот же `skb` (при `rx_ring->rx_tag_wait == true`) первое чтение RXBD info читало старую копию из D-cache.
  3. **Избыточный busy-spin в softirq:** `RTW89_PCI_RX_TAG_RETRY = 100` при отложенном NAPI-механизме тратил лишние циклы CPU.
- **Исправление (коммит [`39dbc8a2d2`](../package/kernel/mac80211/patches/rtl/128-wifi-rtw89-pci-wait-for-the-RX-tag-on-non-coherent-hosts.patch)):**
  - При возврате `false` из `rtw89_pci_rx_tag_wait()` в `rtw89_pci_rxbd_deliver_skbs()` выполняется `rtw89_pci_sync_skb_for_device()`, `rtw89_pci_rxbd_increase(rx_ring, 1)`, освобождение частичного `rx_ring->diliver_skb`, сброс `diliver_desc.ready = false` и возврат `1`.
  - В начале `rtw89_pci_sync_skb_for_device_and_validate_rx_info()` добавлена инвалидация 0-й кеш-линии при `rx_ring->rx_tag_wait == true`.
  - `RTW89_PCI_RX_TAG_RETRY` снижен с `100` до `16`.

### 1.2. `rtw89` (остальные патчи `105`, `122`, `124` и `realtek.mk`)

1. **`122-wifi-rtw89-stop-the-TX-queue-work-with-the-core.patch`:**
   - В `rtw89_core_stop()` сначала отменялся `txq_work`, а затем `txq_reinvoke_work` — обратный порядок допускал повторный запуск `txq_work` из `txq_reinvoke_work` после `rtw89_hci_stop()`.
   - **Статус:** **ИСПРАВЛЕНО** (`cancel_delayed_work_sync(&rtwdev->txq_reinvoke_work)` перенесён перед `cancel_work_sync(&rtwdev->txq_work)`).

2. **`124-wifi-rtw89-don-t-flood-the-console-from-the-data-path.patch`:**
   - Неудавшаяся отправка кадров из `rtwsta->roc_queue` освобождала буфер через `dev_kfree_skb_any(skb)` вместо `ieee80211_free_txskb(rtwdev->hw, skb)`, что ломало учёт TX-буферов mac80211.
   - **Статус:** **ИСПРАВЛЕНО**.

3. **`105-wifi-rtw89-8852c-add-radar-detection-for-the-RTL8832BR.patch`:**
   - При динамической смене регуляторного домена (`rtw89_dfs_set_region()`) не пересчитывался `dfs->rpt_en` и не обновлялся регистр `R_AX_DFS_CFG0` через `rtw89_dfs_hw_rpt()` при работающем радиоинтерфейсе.
   - **Статус:** **ИСПРАВЛЕНО** (с проверкой `test_bit(RTW89_FLAG_RUNNING, rtwdev->flags)` во избежание обращения к регистрам выключенного MAC при `probe()`).

4. **`package/kernel/mac80211/realtek.mk`:**
   - Пакет `KernelPackage/rtw89-8852ce` отключал зависимость от `rtl8852ce-firmware` для `TARGET_realtek_rtl8197f`, но не добавлял зависимость `+TARGET_realtek_rtl8197f:rtw8832br-firmware`.
   - **Статус:** **ИСПРАВЛЕНО** (теперь `rtw8832br-firmware` автоматически подтягивается как зависимость для Cudy WR1500).

### 1.3. `rtw88` (встроенный 2.4 ГГц контроллер RTL8197G, патчи `110`, `114`)

1. **`110-wifi-rtw88-pci-support-WLAN-MACs-integrated-in-a-SoC.patch`:**
   - В `rtw_pci_dma_check()` при несовпадении `rx_tag` после цикла `100 * udelay(10)` выводился нелимитированный `rtw_warn(rtwdev, "pci bus timeout, check dma status\n")`, способный заморозить одноядерный CPU через UART-консоль (38400 baud). Заменено на `dev_warn_ratelimited()`.
   - При ошибке `devm_request_threaded_irq()` в `rtw_pci_soc_probe()` вызывался `ieee80211_unregister_hw(hw)` вместо `rtw_unregister_hw(rtwdev, hw)`. Исправлено в коммите [`b400f27378`](../package/kernel/mac80211/patches/rtl/110-wifi-rtw88-pci-support-WLAN-MACs-integrated-in-a-SoC.patch).

2. **`114-wifi-rtw88-pci-pass-the-payload-of-received-frames-up.patch`:**
   - В `rtw_pci_soc_rx_refill()` аллокация буфера RX (order-1 страница 8 КБ) в контексте NAPI использовала `GFP_ATOMIC` без `__GFP_NOMEMALLOC`, что в отличие от аналогичного патча `123` для `rtw89` позволяло исчерпывать системный аварийный резерв памяти.
   - **Статус:** **ИСПРАВЛЕНО** (`GFP_ATOMIC | __GFP_NOMEMALLOC`).

### 1.4. `mac80211` (патч `393-wifi-mac80211-make-the-power-save-buffer-limits-configurable.patch`)

- **Проблема:** `purge_old_ps_buffers()` вызывалась без блокировки `sta->ps_lock`, одновременно с `ieee80211_sta_ps_deliver_wakeup()`, который удерживает `sta->ps_lock` и сбрасывает `atomic_xchg(&sta->ps_tx_buf_bytes, 0)`. Это приводило к двойному вычитанию `skb->truesize` из `local->ps_buf.bytes` и уходу `sta->ps_tx_buf_bytes` в отрицательные значения (поломка контроля лимитов PS-буфера). Кроме того, счётчики статистики `dropped`, `purged`, `expired` в `debugfs` изменялись неатомарно.
- **Статус:** **ИСПРАВЛЕНО** в коммите [`89354dbd49`](../package/kernel/mac80211/patches/subsys/393-wifi-mac80211-make-the-power-save-buffer-limits-configurable.patch) (взятие `sta->ps_lock` вокруг `skb_dequeue` + вычитания байтов и перевод счётчиков на `atomic_t`).
- **Остаточный риск (см. `20_REMAINING_RISKS.md`):** `purge_old_ps_buffers()` по архитектуре upstream удаляет не более 1 кадра на станцию за вызов и не очищает multicast `bc_buf`, поэтому при множестве спящих клиентов `bytes_limit` может временно превышаться.

## 2. Аудит SPI NOR драйвера (`spi-realtek-spic.c`)

- В функции `realtek_spic_adjust_op_size()` операции записи (`SPI_MEM_DATA_OUT`) без адресной фазы (`!op->addr.nbytes`) усекались до `SPIC_MAX_TX_DATA` (32 байта), хотя `realtek_spic_supports_op()` и аппаратный регистр `addr_len` ограничивают такие транзакции значением `SPIC_MAX_TX_NOADDR_DATA` (3 байта).
- **Статус:** **ИСПРАВЛЕНО** в коммите [`c918be0134`](../target/linux/realtek/files-6.18/drivers/spi/spi-realtek-spic.c).
- **Примечания по оставшимся ограничениям:** драйвер намеренно поддерживает только Single-I/O (`buswidth = 1`) и использует фиксированную частоту/делитель без поддержки `spi-max-frequency` и режимов `CPOL`/`CPHA`, что безопасно для штатного чипа SPI-NOR на плате WR1500, но ограничивает максимальную скорость чтения/записи флеша.
