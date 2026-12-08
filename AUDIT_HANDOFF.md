# Технический отчёт о результатах аудита прошивки OpenWRT-WR1500 (Handoff для независимой проверки)

- **Целевой проект:** `https://github.com/tdrkDev/OpenWRT-WR1500/`
- **Целевое устройство:** **Cudy WR1500 V1.0** (`cudy,wr1500`, `R76`; не совместимо с Cudy AX1500)
- **Форк с результатами аудита и исправлениями:** `https://github.com/kevji1337/OpenWRT-WR1500`
- **Ветка с исправлениями и отчётами:** `audit/firmware-hardening`
- **Сопутствующий полный патч:** [`AUDIT_CHANGES.patch`](AUDIT_CHANGES.patch) (`SHA-256: FA08F223F7700D71D96CC94D070ADE9168F03AFF974AF47196BF5C17413B7EB5`, 178 130 байт, UTF-8 LF, `git diff 72e80657cd92c0a98a6c2664ac4745ff433b054f..1340039fb9`)
- **Дата завершения аудита:** 2026-12-09 +03:00

---

## 1. Исходное состояние

### 1.1. Исходная ветка, commit SHA и версия OpenWrt
- **Исходная ветка исходного кода:** `main` (на GitHub веткой по умолчанию остаётся `docs`, содержащая README, `release.sh`, `recovery_install.py`, `tftp.sh`, `tftp.bat` и изображения).
- **Исходный commit SHA (`main`):** `72e80657cd92c0a98a6c2664ac4745ff433b054f` (`realtek: rtl8365mb: key VID 0 with SVL on the RTL8367D`).
- **Базовый upstream commit OpenWrt:** `220866c5cf` (`bmips: fix iudma table match`, Wed Sep 23 12:18:33 2026 +0000), ревизия `r36593`.
- **Идентификатор версии сборки:** `r36593+79-220866c5cf` (`79` собственных коммитов проекта, автор всех коммитов: Roman Rikhter `<teledurak@gmail.com>`; OpenWrt snapshot с пакетным менеджером `apk-mbedtls 3.0.5-r4`).
- **Релизы upstream-репозитория:** `wr1500-2026.09.27-12.39-snapshot` и `wr1500-2026.09.28-17.40-snapshot` (Latest, соответствует `main @ 72e80657cd`; 0 Issues, 0 Pull Requests на GitHub).
- **Версия ядра Linux и ключевых компонент (`profiles.json`, `.manifest`):**
  - Linux Kernel: **6.18.52** (`vermagic: 20664910df72dc5f8e0669ed0a1ae39c`)
  - Backports `mac80211`: **7.2** (`PKG_RELEASE` увеличен в форке до `r5`)
  - Стандартная библиотека C / GCC runtime в релизном `.manifest`: `libc` (`musl` `1.2.6-r5`), `libgcc1` (`14.4.0-r5`), `libatomic1` (`14.4.0-r5`)

### 1.2. Архитектура устройства и аппаратные ограничения
Перепроверено по [rtl8197f.dtsi](target/linux/realtek/dts/rtl8197f.dtsi), [rtl8197fh_cudy_wr1500.dts](target/linux/realtek/dts/rtl8197fh_cudy_wr1500.dts), [config-6.18](target/linux/realtek/rtl8197f/config-6.18), [target.mk](target/linux/realtek/rtl8197f/target.mk) и внешним источникам:
- **SoC:** Realtek RTL8197FH-VE5-CG (одноядерный **MIPS 24Kc**, ISA `MIPS32r2`, `CONFIG_CPU_LITTLE_ENDIAN=y`, штатно **1000 МГц**, I-cache 64 KiB, D-cache 32 KiB, кеш-линия 32 байта `CONFIG_MIPS_L1_CACHE_SHIFT=5`, опциональный программный разгон 1050–1200 МГц).
- **RAM:** 128 MiB DDR2 (`0x0..0x8000000`), с выделенным буфером `ramoops@7000000` (`0x28000` = 160 KiB).
- **Flash:** 16 MiB SPI-NOR (`XM25QH128DHIQ`), контроллер Realtek SPIC (только single-I/O, 64-байтный FIFO, без аппаратного wear-leveling).
- **Коммутатор Ethernet:** внешний Realtek RTL8367RB-VC (`family D`, chip ID `0x0030` / `0x6642`, RGMII с CPU-портом 0 SoC и портом 7 коммутатора, управление SMI через GPIO56/GPIO55), 3 LAN (`lan1=port@3`, `lan2=port@0`, `lan3=port@1`) + 1 WAN (`wan=port@2`).
- **Wi-Fi 2.4 ГГц:** встроенный в SoC контроллер RTL8197G (`0x18640000`, IRQ 29, 802.11b/g/n 2T2R, драйвер `rtw88`).
- **Wi-Fi 5 ГГц:** внешний чип RTL8832BR(E) на шине PCIe 1.1 Gen1 (`pci10ec,b832`, 802.11ax 2T2R до 80 МГц, драйвер `rtw89`).
- **Критические аппаратные ограничения:**
  1. **Отсутствие аппаратной когерентности DMA (`CONFIG_DMA_NONCOHERENT=y`):** MIPS 24Kc не префетчит память и требует строгих инвалидаций кеша `dma_sync_*_for_device` перед чтением DMA-данных и повторных проверок RX-тегов.
  2. **1 ядро без SMP:** маршрутизация, PPPoE, WireGuard (ChaCha20-Poly1305 без векторных расширений), mac80211 и LuCI делят один поток CPU.
  3. **Блокирующая UART-консоль 38400 baud (`console=ttyS0,38400`):** вывод одной строки лога в контексте IRQ/softirq тормозит весь CPU примерно на 15–30 мс.
  4. **Зависание шины SoC при обращении к обесточенному/упавшему PCIe:** отсюда жёсткий workaround `panic_on_link_down=1` в `pcie-realtek.c`.
  5. **Выравнивание (Alignment):** MIPS 24Kc не поддерживает невыровненный 32/64-битный доступ в железе.
  6. **Отсутствие читаемого в Linux термодатчика:** в `rtl8197f/config-6.18` нет `hwmon` сенсора температуры SoC.

### 1.3. Объём и границы проведённого аудита
Аудит сосредоточен на **93 модифицированных и добавленных файлах проекта (`+26676 / -54` строк)** относительно `220866c5cf`, а также на бинарных и релизных артефактах `wr1500-2026.09.28-17.40-snapshot` и скриптах ветки `docs`. Не проводился слепой разбор неизменённого upstream OpenWrt или стандартных пакетов из удалённых фидов.

### 1.4. Проверенные компоненты, файлы и зависимости
- **Платформа, ядро, DTS и загрузчик:** `rtl8197f.dtsi`, `rtl8197fh_cudy_wr1500.dts`, `rtl8197f/{config-6.18,target.mk}`, `board.d/{02_network,04_defaults}`, `rtl8197f.mk`, `scripts/realtek-cvimg.py`, `rt-loader/src/{board.c,main.c,memory.c}`, `spi-realtek-spic.c`, `rtl819x_wdt.c`, `pcie-realtek.c`, `phy-rtk-pcie.c`, патчи `300-04`, `300-05`, `308`, `320`, `321`, `332`, `platform.sh`.
- **Сеть / DSA / Offload:** `rtl8197f_eth.{c,h}`, `rtl8197f_nat.c`, `rtl8366_smi.{c,h}`, `rtl8367b.c`, патчи `719`, `725`, `726`, `727`.
- **Wi-Fi и `mac80211`:** `package/kernel/mac80211/{Makefile,realtek.mk}`, `subsys/393-*.patch`, вся серия `rtl/100..131` (`rtw88` и `rtw89`), рецепты `rtw8197g-firmware` и `rtw8832br-firmware`.
- **User space и установка:** `cudy-bdinfo-read.c`, `luci-app-cpuclk` (`cpuclk.js`, `init.d/cpuclk`, RPCD ACL), `010-jshn-keep-key-names-when-loading-JSON.patch`, `uci-defaults.sh`, `uhttpd.config`, `dropbear.config`, `dhcp.conf`, `recovery_install.py`, `tftp.{sh,bat}`, `release.sh`.
- **Supply Chain и бинарные артефакты:** `version.buildinfo`, `feeds.buildinfo`, `profiles.json`, `config.buildinfo`, `sha256sums`, `.manifest`, `C:\programming\WR1500\recovery.bin`, индексы и пакет `luci-theme-proton2025-1.4.2-r1.apk` на `https://packages.tdrk.dev/wr1500-2026.09.28-17.40-snapshot/`.

### 1.5. Непроверенные компоненты (ограничения и пробелы)
1. **Фактическая компиляция `make`** и применение `quilt` поверх полного дерева OpenWrt/ядра на текущем Windows-хосте (заблокировано отсутствием работающего демона Docker Desktop и `mipsel-openwrt-linux-gcc`).
2. **Физическое тестирование на плате Cudy WR1500 V1.0** (температурный режим, реальная работа DMA/NAPI, `rtl8197f_nat`, DFS, возврат на сток 2.3.10, работа в сценарии PPPoE + WireGuard + PBR).
3. **Исходники сторонних фидов (`packages`, `luci`, `routing`, `telephony`, `video`)** в части полного исходного кода пакетов (`pbr`, `smartdns`, `dnsmasq`, `firewall4`) — проверялись их манифест-версии и локальный `dnsmasq/Makefile` в дереве OpenWrt (`./scripts/feeds update` на Windows не запускался).
4. **Аудит исходного кода `luci-theme-proton2025`** невозможен по Git-репозиторию (в репозитории отсутствует `/home/tdrk/openwrt/stock/custom-feed`); проверена только декомпрессированная бинарная копия `.apk` с `packages.tdrk.dev`.
5. **Автоматический статический анализ (`cppcheck`, `clang`, `shellcheck`) и fuzzing** — соответствующие инструменты отсутствуют в текущей среде Windows (выполнен ручной аудит + собственный Python-валидатор unified diff, `py_compile`, юнит-тест `realtek-cvimg.py` и `sh -n`).

---

## 2. Найденные проблемы

### 2.1. Подтверждённые уязвимости и дефекты

#### WR-01 — Остановка (stall) RX-кольца 5 ГГц, устаревший кеш и NAPI spin в `rtw89`
- **Критичность:** **Critical**
- **Файл и строки (до правки):** `package/kernel/mac80211/patches/rtl/128-wifi-rtw89-pci-wait-for-the-RX-tag-on-non-coherent-hosts.patch` — строки `90`, `110–111`, `205–226` (внутри `drivers/net/wireless/realtek/rtw89/pci.c`).
- **Первопричина:**
  1. При таймауте `rtw89_pci_rx_tag_wait()` на RXQ ветка `if (ret)` переходила на `goto err_sync_device`, который возвращает `0` **без продвижения индекса `bd_ring->wp`**. Одновременно патч `128` удалил резервный вызов `rtw89_pci_rxbd_increase(rx_ring, cnt)` при `rx_cnt == 0` в `rtw89_pci_rxbd_deliver()`.
  2. На следующем NAPI-опросе (после `rx_tag_wait == true`) функция `rtw89_pci_sync_skb_for_device_and_validate_rx_info()` вызывала `rtw89_pci_sync_skb_for_cpu()`, который на non-prefetch MIPS 24Kc (`DMA_FROM_DEVICE`) является пустой операцией, не сбрасывая 0-ю кеш-линию от предыдущего чтения.
  3. Счётчик `RTW89_PCI_RX_TAG_RETRY` был равен `100` в softirq при наличии отложенного NAPI.
- **Условия возникновения:** Любой сбой порядка/потеря RX-тега на RTL8832BR (высокая нагрузка 5 ГГц, переполнение/помехи DMA).
- **Практические последствия:** Полное невосстановимое зависание RX-кольца 5 ГГц Wi-Fi (`wp` навсегда застревает на одном буфере) и возможная утечка/рассинхронизация многосегментного `diliver_skb`.
- **Доказательства:** Непосредственная трассировка кода патча `128` (`lines 205–226`) относительно `103` и `124`: в `rtw89_pci_release_tx_skbs()` (RPQ, строки `232–240`) автор направил таймаут на `goto out` (которое вызывает `rtw89_pci_rxbd_increase(rx_ring, 1)` и возвращает `1`), а в `rtw89_pci_rxbd_deliver_skbs()` (RXQ) забыл сделать аналогичный пропуск и очистку `diliver_skb`.
- **Статус исправления:** **Исправлено** (коммиты `39dbc8a2d2`, `f909b6092f`). При возврате `false` из `rtw89_pci_rx_tag_wait()` вызываются `rtw89_pci_sync_skb_for_device()`, `rtw89_pci_rxbd_increase(rx_ring, 1)`, очистка `diliver_skb` и `diliver_desc.ready = false`, возвращается `1`. Добавлена инвалидация 0-й кеш-линии при `rx_ring->rx_tag_wait`, retry снижен до `16`.
- **Остаточные риски:** Требуется стендовая нагрузка 5 ГГц на реальном WR1500 для подтверждения отсутствия регрессий под высоким PPS.

#### WR-02 — Гонка без блокировки и отрицательное переполнение счётчиков PS-буфера в `mac80211`
- **Критичность:** **High**
- **Файл и строки:** `package/kernel/mac80211/patches/subsys/393-wifi-mac80211-make-the-power-save-buffer-limits-configurable.patch` — строки `62–64`, `105`, `162`, `179`, `247–254`, `259`, `294` (`debugfs.c`, `ieee80211_i.h`, `sta_info.c`, `tx.c`).
- **Первопричина:** В `purge_old_ps_buffers()` вызов `skb_dequeue(&sta->ps_tx_buf[ac])` и `atomic_sub(skb->truesize, ...)` выполнялся без захвата `sta->ps_lock`, тогда как `ieee80211_sta_ps_deliver_wakeup()` под `sta->ps_lock` делает `skb_queue_splice_tail_init` и затем `atomic_xchg(&sta->ps_tx_buf_bytes, 0)`. Кроме того, `ps_buf.dropped`, `purged` и `expired` изменялись неатомарно (`u32`).
- **Условия возникновения:** Одновременное пробуждение энергосберегающего Wi-Fi-клиента и превышение порога буферизации (`ieee80211_ps_buf_full()`).
- **Практические последствия:** Двойное вычитание `skb->truesize` из `local->ps_buf.bytes` и уход `sta->ps_tx_buf_bytes` в отрицательные значения (`int bytes = atomic_read(...) < 0`), отключающий ограничение по памяти (`2 MiB`) на устройстве со 128 МБ RAM.
- **Доказательства:** Сравнение `393:179` (`ieee80211_sta_ps_deliver_wakeup`) и `393:247–254` (`purge_old_ps_buffers`).
- **Статус исправления:** **Исправлено** (коммит `89354dbd49`). `purge_old_ps_buffers()` берёт `spin_lock_irqsave(&sta->ps_lock, flags)` вокруг `skb_dequeue`, `skb_queue_len` и вычитания байтов; счётчики `dropped`/`purged`/`expired` переведены на `atomic_t`.
- **Остаточные риски:** Унаследованное ограничение: `purge_old_ps_buffers()` удаляет не более 1 кадра на станцию за срабатывание и не затрагивает `bc_buf` (см. `WR-15`).

#### WR-03 — Архитектурный обход `firewall4` / `conntrack` в аппаратном NAT RTL8197F
- **Критичность:** **High**
- **Файл и строки:** `target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_nat.c` (архитектура таблиц NAPT, `ROUTE_PROCESS_ARP`, outbound hash matching).
- **Первопричина:**
  1. Аппаратная запись outbound NAPT в движке RTL8197F хранит внутренний IP:порт и внешний SNAT IP:порт, но не осуществляет строгую 5-tuple проверку удалённого IP:порта, опираясь на 4-way хеш-группу (`nat_hash1` с 8-битным индексом) и настройки `udp_outbound=1` / non-SYN TCP.
  2. Аппаратная таблица маршрутов с `ROUTE_PROCESS_ARP` позволяет switch core напрямую пересылать трафик между локальными offloaded-подсетями в обход `nftables` / `conntrack`.
- **Условия возникновения:** Включён `Hardware flow offloading` в `firewall4` при наличии активных offloaded-сессий (внутри LAN или между подсетями).
- **Практические последствия:** Локальный клиент (с вероятностью 1/256 коллизии хеша на активной сессии) или трафик между двумя offloaded LAN/Guest интерфейсами может обойти правила `nftables` / `pbr` / Kill Switch.
- **Доказательства:** Анализ структуры таблиц и регистров SWCORE в `rtl8197f_nat.c` (`nat_napt_add()`, конфигурация таблицы маршрутизации/VLAN). **Примечание для PPPoE:** `rtl8197f_nat` НЕ поддерживает PPPoE-инкапсуляцию, поэтому при WAN по PPPoE аппаратный offload для транзитного WAN-трафика вообще не активируется.
- **Статус исправления:** **Не исправлено** (ограничение аппаратного ASIC и недостаток публичной документации SWCORE без риска поломки HW NAT на устройстве без доступа к железу; документировано).
- **Остаточные риски:** Высокий риск обхода межсегментной фильтрации/Kill Switch при использовании `Hardware flow offloading` на не-PPPoE WAN либо при включении offload на гостевых интерфейсах.

#### WR-04 — Блокировка CPU консолью UART и исчерпание памяти в `rtw88` (2.4 ГГц)
- **Критичность:** **High**
- **Файлы и строки:**
  - `package/kernel/mac80211/patches/rtl/110-wifi-rtw88-pci-support-WLAN-MACs-integrated-in-a-SoC.patch` (строки `432–433`, `665`)
  - `package/kernel/mac80211/patches/rtl/114-wifi-rtw88-pci-pass-the-payload-of-received-frames-up.patch` (строка `98`)
- **Первопричина:**
  1. `rtw_pci_dma_check()` печатал нелимитированный `rtw_warn()` при таймауте RX-тега.
  2. При ошибке `devm_request_threaded_irq()` в `rtw_pci_soc_probe()` вызывался `ieee80211_unregister_hw()` в обход `rtw_unregister_hw()`.
  3. `rtw_pci_soc_rx_refill()` запрашивал order-1 (8 KiB) RX-буферы с `GFP_ATOMIC` без `__GFP_NOMEMALLOC`.
- **Условия возникновения:** Поток таймаутов DMA или нехватка фрагментированной памяти при нагрузке 2.4 ГГц на 128 МБ RAM.
- **Практические последствия:** Заморозка одноядерного CPU из-за синхронного вывода в `38400`-бодовый UART (`15–30` мс/строку) либо истощение резерва памяти ядра.
- **Статус исправления:** **Исправлено** (`b400f27378`, `f909b6092f`): `dev_warn_ratelimited()`, `rtw_unregister_hw()`, `GFP_ATOMIC | __GFP_NOMEMALLOC`.

#### WR-05 — Смешение L3-интерфейсов, пропуск PPPoE/CVLAN и невыровненный ETH mangle в `rtl8197f_nat.c`
- **Критичность:** **Medium–High**
- **Файл и строки:** `target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_nat.c` — строки `191–195`, `244–247`, `455–503`, `723`, `1084`, `1217`, `1340–1346`, `1402–1406`.
- **Первопричина:** `nat_netif_get()` искал совпадение только по MAC-адресу, объединяя разные L3-интерфейсы с одинаковым MAC в один `NAT_VID`; `nat_rule_parse()` проверял только `FLOW_DISSECTOR_KEY_VLAN` (без `CVLAN` и `PPPOE`); `nat_rule_mangle()` допускал смещение `offset` для Ethernet не кратное 4.
- **Практические последствия:** Нарушение L2/L3-изоляции при совпадении MAC двух интерфейсов; некорректная попытка аппаратного offload для Q-in-Q / PPPoE; потенциально ошибочная запись MAC-заголовка при невыровненном `pedit`/`mangle`.
- **Статус исправления:** **Исправлено** (`2bc5b4bacf`).

#### WR-06 — OOB-чтение заголовков, порча клонированных `sk_buff` и deadlock NAPI в `rtl8197f_eth.c`
- **Критичность:** **Medium**
- **Файл и строки:** `target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_eth.c` — строки `238`, `496–555`, `574–587`, `1006–1048`, `1221–1231`.
- **Первопричина:**
  1. `rtl8197f_eth_tx_offload()` обращался к `ethhdr`, `vlan_ethhdr`, `iph->ihl` без проверки `skb_headlen(skb)`, хранил `skb_checksum_start_offset()` (возвращает `int`) в `unsigned int`, проверял для TCP TSO только `sizeof(struct udphdr)` (8 байт вместо `sizeof(struct tcphdr)` = 20 байт) и не проверял `th->doff >= 5` / выход за `skb->len`.
  2. `rtl8197f_eth_dsa_untag()` сдвигал заголовки через `memmove()` без `skb_ensure_writable()`.
  3. В `rtl8197f_eth_stop()` отсутствовал `synchronize_irq(ndev->irq)`, а при ошибке `rtl8197f_eth_open()` внутри `reset_work`/`set_ringparam` повторный вызов `ndo_stop` вешал ядро на `napi_disable()` под `rtnl_lock`.
- **Статус исправления:** **Исправлено** (`b96e828b65`).

#### WR-07 — Ошибки управления очередями, DFS, освобождением TX SKB и зависимостью прошивки в `rtw89`
- **Критичность:** **Medium**
- **Файлы и строки:**
  - `122-wifi-rtw89-stop-the-TX-queue-work-with-the-core.patch` (строки `61–63`): `txq_work` отменялся до `txq_reinvoke_work` (обратный порядок допускает перезапуск `txq_work` после `rtw89_hci_stop()`).
  - `124-wifi-rtw89-don-t-flood-the-console-from-the-data-path.patch` (строка `95`): `dev_kfree_skb_any(skb)` в `roc_queue` вместо `ieee80211_free_txskb()`.
  - `105-wifi-rtw89-8852c-add-radar-detection-for-the-RTL8832BR.patch` (строки `626–642`): `rtw89_dfs_set_region()` не обновлял `dfs->rpt_en` и не перенастраивал аппаратный радар `R_AX_DFS_CFG0` при смене страны на лету.
  - `package/kernel/mac80211/realtek.mk` (строка `594`): для `rtl8197f` убрана `rtl8852ce-firmware`, но не добавлена обязательная `rtw8832br-firmware`.
- **Статус исправления:** **Исправлено** (`39dbc8a2d2`, `f909b6092f`).

#### WR-08 — Переполнение буфера записи в `spi-realtek-spic.c` и переполнение цикла/кеш-барьеры в `rt-loader`
- **Критичность:** **Medium**
- **Файлы и строки:**
  - `target/linux/realtek/files-6.18/drivers/spi/spi-realtek-spic.c` (строки `128–130`): `adjust_op_size()` для `SPI_MEM_DATA_OUT` без адресной фазы возвращал `32` байта вместо аппаратного лимита `SPIC_MAX_TX_NOADDR_DATA` (`3`).
  - `target/linux/realtek/image/rt-loader/src/memory.c` (строки `24–43`): при `count == 0` происходил беззнаковый underflow `count - 1`, а после цикла инвалидации кеша отсутствовали `sync; ehb`.
- **Статус исправления:** **Исправлено** (`c918be0134`).

#### WR-09 — Ошибки барьеров/HW_STRAP при раннем разгоне и небезопасная работа `/etc/init.d/cpuclk`
- **Критичность:** **Medium**
- **Файлы и строки:**
  - `target/linux/realtek/patches-6.18/300-05-realtek-rtl8197f-apply-the-CPU-clock-stored-in-flash.patch` (строки `156–160`, `189–196`, `238–240`): чтение WPS GPIO сразу после записи направления без readback/`__sync()`; отсутствие `sync` до инструкции `wait`; маска `HW_STRAP` не очищала `BIT(14)` (`200 MHz`) и логика пропуска не проверяла `BIT(14) | GENMASK(20, 19)`.
  - `package/utils/luci-app-cpuclk/root/etc/init.d/cpuclk` (строки `25–40`, `67`): фиксированный путь `/tmp/cpuclk.rec`, отсутствие валидации `12..15` в `stored_clock()` и игнорирование ошибок `mtd`.
- **Статус исправления:** **Исправлено** (`c918be0134`).

#### WR-10 — Текстовый режим и граничные ошибки парсера `cudy-bdinfo-read.c`
- **Критичность:** **Low**
- **Файл и строки:** `package/utils/cudy-bdinfo-read/src/cudy-bdinfo-read.c` (строки `244`, `269–274`, `326`): открытие бинарного раздела в режиме `"r"`, сбой при `BDINFO_END` на смещении `0` и при окончаниях `\r\n`.
- **Статус исправления:** **Исправлено** (`c918be0134`).

#### WR-11 — Отключённые `STACKPROTECTOR` и `KALLSYMS` в релизном конфиге
- **Критичность:** **Medium**
- **Файл и строки:** `release_artifacts/config.buildinfo` — строки `10` (`CONFIG_KERNEL_CC_STACKPROTECTOR_NONE=y`) и `14` (`# CONFIG_KERNEL_KALLSYMS is not set`).
- **Первопричина / Последствия:** Отсутствует защита ядра canary от stack buffer overflow и символы в стеках `ramoops`.
- **Статус исправления:** **Не исправлено** (требуется пересборка с `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y` и `CONFIG_KERNEL_KALLSYMS=y`).

#### WR-12 — Ослабление фильтрации ключей JSON в `jshn -r`
- **Критичность:** **Medium**
- **Файл и строки:** `package/libs/libubox/patches/010-jshn-keep-key-names-when-loading-JSON.patch` — строки `18–28`.
- **Первопричина:** Вместо замены всех символов кроме `isalnum` на `_` патч разрешает произвольные символы (экранируя только `'`).
- **Практические последствия:** Расширение риска shell-инъекции при обработке через `eval $(jshn -r ...)` недоверенных JSON в скриптах OpenWrt.
- **Статус исправления:** **Не исправлено** (требует оценки совместимости с `board.json` для сужения до whitelist `[A-Za-z0-9_.:-]`).

#### WR-13 — Паника ядра по умолчанию при потере линка PCIe (`panic_on_link_down=1`)
- **Критичность:** **Medium**
- **Файл и строки:** `target/linux/realtek/files-6.18/drivers/pci/controller/pcie-realtek.c` — строки `41`, `226–231`.
- **Первопричина / Последствия:** При 3 последовательных проверках (`~3` с) без link-up драйвер вызывает `panic()`, полностью роняя роутер (и проводной WAN/LAN) ради перезагрузки через watchdog.
- **Статус исправления:** **Не исправлено** (требует проверки на железе при реальной деградации PCIe 8832BR).

#### WR-14 — Невоспроизводимый локальный фид `custom-feed` (`luci-theme-proton2025`) и сторонний хостинг пакетов
- **Критичность:** **Medium**
- **Файл и строки:** `release_artifacts/feeds.buildinfo:6` (`src-link custom /home/tdrk/openwrt/stock/custom-feed`), `release_artifacts/config.buildinfo`.
- **Последствия:** Невозможность воспроизвести сборку с точным `.config` релиза из Git без внешнего бинарника; сторонний хост `packages.tdrk.dev`.
- **Статус исправления:** **Не исправлено** (архитектура публикации автора; бинарный `.apk` проинспектирован).

#### WR-15 — Утечка памяти/ограниченная очистка в `purge_old_ps_buffers()` (`393`) и `rtw89` `101`
- **Критичность:** **Low–Medium**
- **Файлы и строки:**
  - `393-...patch`: `purge_old_ps_buffers()` удаляет максимум 1 кадр на STA за цикл и не чистит `bc_buf`.
  - `101-wifi-rtw89-read-board-data-from-the-device-tree.patch:107–118`: обнуление `wiphy->bands[band] = NULL` без `kfree(sband)` (утечка однократная при `probe()` ~несколько КБ), а в `rtw89_efuse_apply_nvmem()` не пробрасывается `-EPROBE_DEFER`.
- **Статус исправления:** **Не исправлено** (незначительный/редкий эффект, зафиксировано в незакрытых рисках).

#### WR-16 — Недочёты клиентского скрипта прошивки `recovery_install.py` (ветка `docs`)
- **Критичность:** **Low**
- **Файл и строки:** `C:\programming\WR1500\recovery_install.py` — строки `10` vs `52`, `64–76`.
- **Первопричина:** Докстринг советует подключать кабель в LAN, ошибка — в WAN (`README.md` подтверждает WAN); цикл `tftp_put` не игнорирует дубликаты ACK без повторной отправки `DATA`; не проверяется верхний лимит 16000 КБ.
- **Статус исправления:** **Не исправлено** (оставлено вне репозитория кода `OpenWRT-WR1500`, в ветке `docs`).

---

### 2.2. Потенциальные проблемы и неполная функциональность (требуют дальнейшего анализа/проверки)
- **PP-01:** `spi-realtek-spic.c` игнорирует `spi-max-frequency`, `SPI_CPOL`/`SPI_CPHA` и Dual/Quad SPI (ограничивает пропускную способность флеша, не нарушает функциональность штатного чипа `XM25QH128DHIQ`).
- **PP-02:** Повторный тест `rtw89_pci_napi_poll()` в `128` (`lines 321–323`): возврат `budget` при `rx_tag_wait == true` гарантирует повторный polling без потери событий, однако при 100% частоте поздних тегов в течение 1–2 jiffies грузит NAPI.
- **PP-03:** В `release_artifacts/config.buildinfo` включены `CONFIG_FEED_routing=m`, `telephony=m`, `video=m`, но на `packages.tdrk.dev` эти 3 индекса отдают `404` (`base`, `luci`, `packages`, `custom`, `targets/...` отдают `200 OK`).

### 2.3. Опровергнутые гипотезы (False Positives)
1. **FP-01 (`rtl8197f_nat.c` `flow_block_cb_remove`):** гипотеза о двойном `list_del` и порче `f->cb_list` **опровергнута** — ядро использует `list_move(&block_cb->list, ...)`, а драйвер использует независимое поле `block_cb->driver_list`.
2. **FP-02 (`rtl8197f_nat.c` `flow_offload_eth_src` endianness):** проверка маски `0xffff` в `nat_rule_mangle()` подтвердила, что на little-endian MIPS `~htonl(0xffff)` действительно равно `0x0000ffff`.
3. **FP-03 (бэкдор в `custom/packages.adb`):** распаковка и чтение `luci-theme-proton2025-1.4.2-r1.apk` (1 415 800 байт) подтвердили отсутствие скрытых бинарников/бэкдоров (единственный внешний URL в JS — проверка обновлений темы на `api.github.com`).

---

## 3. Внесённые изменения

### 3.1. Полный список изменённых, добавленных и удалённых файлов
Удалённых файлов: **0**.
Добавленных файлов: **22 документа отчётов** в `audit/` (`00_EXECUTIVE_SUMMARY.md` .. `20_REMAINING_RISKS.md`, `PROGRESS.md`).
Изменённых файлов кода и патчей (**15 файлов**, коммиты `b96e828b65..f909b6092f`):
1. `target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_eth.c` (`+38 / -7`)
2. `target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_nat.c` (`+17 / -7`)
3. `package/kernel/mac80211/patches/rtl/128-wifi-rtw89-pci-wait-for-the-RX-tag-on-non-coherent-hosts.patch`
4. `package/kernel/mac80211/patches/rtl/122-wifi-rtw89-stop-the-TX-queue-work-with-the-core.patch` (`+1 / -1`)
5. `package/kernel/mac80211/patches/rtl/124-wifi-rtw89-don-t-flood-the-console-from-the-data-path.patch` (`+2 / -1`)
6. `package/kernel/mac80211/patches/rtl/105-wifi-rtw89-8852c-add-radar-detection-for-the-RTL8832BR.patch` (`+14 / -3` итог)
7. `package/kernel/mac80211/realtek.mk` (`+1 / -1`)
8. `package/kernel/mac80211/patches/rtl/110-wifi-rtw88-pci-support-WLAN-MACs-integrated-in-a-SoC.patch`
9. `package/kernel/mac80211/patches/rtl/114-wifi-rtw88-pci-pass-the-payload-of-received-frames-up.patch` (`+1 / -1`)
10. `package/kernel/mac80211/patches/subsys/393-wifi-mac80211-make-the-power-save-buffer-limits-configurable.patch` (`+18 / -12`)
11. `target/linux/realtek/files-6.18/drivers/spi/spi-realtek-spic.c` (`+6 / -2`)
12. `target/linux/realtek/image/rt-loader/src/memory.c` (`+15 / -2`)
13. `target/linux/realtek/patches-6.18/300-05-realtek-rtl8197f-apply-the-CPU-clock-stored-in-flash.patch` (`+10 / -5`)
14. `package/utils/luci-app-cpuclk/root/etc/init.d/cpuclk` (`+24 / -8`)
15. `package/utils/cudy-bdinfo-read/src/cudy-bdinfo-read.c` (`+12 / -4`)

### 3.2. Список коммитов ветки `audit/firmware-hardening` (от `72e80657cd`)

| Порядок | Commit SHA | Сообщение |
|---|---|---|
| 1 | `b96e828b65` | `realtek: rtl8197f_eth: harden TX offload bounds, DSA untag, and stop idempotency` |
| 2 | `2bc5b4bacf` | `realtek: rtl8197f_nat: isolate netif entries by ifindex and reject CVLAN/PPPoE flows` |
| 3 | `39dbc8a2d2` | `mac80211: rtw89: fix RX tag wait stall, work cancellation order, and DFS region update` |
| 4 | `b400f27378` | `mac80211: rtw88: ratelimit DMA timeout warning, fix unregister path, and guard RX allocations` |
| 5 | `89354dbd49` | `mac80211: synchronize PS buffer purge with sta->ps_lock and atomic counters` |
| 6 | `c918be0134` | `realtek: harden SPIC op sizing, loader cache flush, cpuclk, and bdinfo reader` |
| 7 | `f909b6092f` | `mac80211: align unified diff hunk headers after patch edits` |
| 8 | `1340039fb9` | `docs(audit): add comprehensive firmware audit reports and validation plan` |

*(Плюс отдельный финальный коммит с `AUDIT_HANDOFF.md` и `AUDIT_CHANGES.patch` в корне ветки `audit/firmware-hardening`.)*

### 3.3. Ключевые фрагменты diff (до / после)

Полный diff вынесен в [`AUDIT_CHANGES.patch`](AUDIT_CHANGES.patch). Ключевые правки:

1. **Исправление RX stall в `128` (`rtw89/pci.c`):**
```diff
 	ret = rtw89_pci_sync_skb_for_device_and_validate_rx_info(rtwdev, rx_ring, skb);
 	if (ret) {
-		rtw89_err_ratelimited(rtwdev, "failed to update %d RXBD info: %d\n",
-				      bd_ring->wp, ret);
-		goto err_sync_device;
+		if (rtw89_pci_rx_tag_wait(rtwdev, rx_ring, skb))
+			return 0;
+		/* Tag never arrived: skip the stuck buffer instead of stalling */
+		rtw89_pci_sync_skb_for_device(rtwdev, skb);
+		rtw89_pci_rxbd_increase(rx_ring, 1);
+		if (rx_ring->diliver_skb) {
+			dev_kfree_skb_any(rx_ring->diliver_skb);
+			rx_ring->diliver_skb = NULL;
+		}
+		rx_ring->diliver_desc.ready = false;
+		return 1;
 	}
```

2. **Синхронизация PS-буфера в `393` (`net/mac80211/tx.c`):**
```diff
+			unsigned long flags;
+
+			spin_lock_irqsave(&sta->ps_lock, flags);
 			skb = skb_dequeue(&sta->ps_tx_buf[ac]);
 			total += skb_queue_len(&sta->ps_tx_buf[ac]);
 			if (skb) {
+				atomic_sub(skb->truesize, &sta->ps_tx_buf_bytes);
+				atomic_sub(skb->truesize, &local->ps_buf.bytes);
+			}
+			spin_unlock_irqrestore(&sta->ps_lock, flags);
+			if (skb) {
 				purged++;
```

3. **Границы заголовков и защита `napi_disable` в `rtl8197f_eth.c`:**
```diff
+	if (skb_headlen(skb) < ETH_HLEN)
+		goto sw;
...
+	if (l4 < (int)l3 || l4 + sizeof(struct udphdr) > skb_headlen(skb))
+		goto sw;
...
+	hdrlen = th->doff * 4;
+	if (th->doff < 5 || l4 + hdrlen > skb->len)
+		goto sw;
...
+	if (skb_ensure_writable(skb, 2 * ETH_ALEN + RTL8197F_ETH_DSA_TAG_LEN))
+		return -ENOMEM;
...
+	synchronize_irq(ndev->irq);
 	napi_disable(&eth->napi);
```

4. **Изоляция `netif` и PPPoE/CVLAN в `rtl8197f_nat.c`:**
```diff
-		} else if (ether_addr_equal(netif->mac, mac)) {
+		} else if (netif->ifindex == ifindex &&
+			   ether_addr_equal(netif->mac, mac)) {
...
+	    flow_rule_match_key(fr, FLOW_DISSECTOR_KEY_CVLAN) ||
+	    flow_rule_match_key(fr, FLOW_DISSECTOR_KEY_PPPOE))
```

### 3.4. Возможные регрессии и отличия от upstream / первоначального форка
- **Возможные регрессии:**
  1. `rtl8197f_eth_stop()`: вызов `synchronize_irq(ndev->irq)` в контексте `rtnl_lock` теоретически уязвим к deadlock, только если IRQ-обработчик сам ждёт `rtnl_lock` (проверено: в `rtl8197f_eth.c` IRQ handler планирует NAPI/tx timeout, `rtnl_lock` не берёт).
  2. `128`: снижение `RTW89_PCI_RX_TAG_RETRY` с `100` до `16` может чаще переводить кадр в `rx_tag_wait` (до 1 jiffy), если задержка DMA на 8832BR обычно занимает `17..100` кеш-промахов (~5–30 мкс); легко тюнингуется.
  3. `105`: вызов `rtw89_dfs_hw_rpt()` при смене региона (`rtw89_dfs_set_region`) обусловлен флагом `RTW89_FLAG_RUNNING` — если во время сканирования или при частичном power-save MAC уже выключен, требуется проверка флага питания `RTW89_FLAG_POWERON`.
- **Отличия от upstream OpenWrt и форка:** весь новый функционал (порт RTL8197F, `rtl8197f_eth`/`nat`, `rtl8365mb`, `rtw88` 8197G, `rtw89` 8832BR, `spic`, `wdt`, `cpuclk`, `bdinfo`) унаследован из 79 коммитов форка; наши правки строго консервативны и направлены только на исправление подтверждённых багов.

---

## 4. Безопасность прошивки

1. **Бэкдоры, телеметрия и скрытые подключения:** не обнаружены ни в `OpenWRT-WR1500/main`, ни в декомпрессированном `luci-theme-proton2025-1.4.2-r1.apk`. Единственный сторонний сетевой вызов темы — клиентский запрос браузера администратора к `https://api.github.com/repos/ChesterGoodiny/luci-theme-proton2025/releases/latest`.
2. **Supply chain и зависимости:**
   - Базовый снимок `r36593` использует локальный невоспроизводимый `custom-feed` (`/home/tdrk/openwrt/stock/custom-feed`) и бинарные Wi-Fi блобы `rtw8197g_fw.bin` (60 368 B) и `rtw8832br_fw.bin` (951 288 B) из стоковой прошивки без проверяемых URL в Makefile.
   - `feeds.conf.default` не фиксирует commit SHA фидов (фиксация есть только в `feeds.buildinfo` релиза).
3. **Репозитории APK и криптографическая проверка:**
   - В прошивке используется пакетный менеджер `apk-mbedtls 3.0.5-r4` и `openwrt-keyring 2025.12.10`.
   - `https://packages.tdrk.dev/wr1500-2026.09.28-17.40-snapshot/` обслуживается по HTTPS; проверка `custom/packages.adb` (469 байт) подтвердила ASN.1 DER ECDSA-подпись (`0x30 0x46 0x02 0x21 ...`).
   - В индексе `packages.tdrk.dev` три фида (`routing`, `telephony`, `video`) возвращают `HTTP 404` на `index.json`.
4. **Известные CVE (с учётом версий в `.manifest`):**
   - Используются свежие апстрим-компоненты конца сентября 2026: `kernel 6.18.52`, `libmbedtls21 3.6.7-r1`, `libopenssl3 3.5.8-r3`, `dnsmasq 2.93-r3`, `dropbear 2026.94-r2`, `busybox 1.38.0-r3`, `nftables-json 1.1.6-r4`, `wireguard-tools 1.0.20260223-r2`, `wpad-basic-mbedtls 2026.08.07`. Специфических известных устаревших пакетов не выявлено (при этом полная база CVE для ветки snapshot не сопоставлялась автоматически ввиду отсутствия NVD-сканера на хосте). Критический пробел сборки — отключённый `CONFIG_KERNEL_CC_STACKPROTECTOR_NONE=y`.
5. **Ядро Linux и драйверы Realtek:** основные баги памяти, гонок, утечек при ошибках и OOB в `rtl8197f_eth.c`, `rtl8197f_nat.c`, `rtw89` (`105`, `122`, `124`, `128`), `rtw88` (`110`, `114`), `mac80211` (`393`), `spi-realtek-spic.c`, `300-05` исправлены. Открытыми остаются `WR-03` (HW NAPT), `WR-11` (stackprotector) и `WR-13` (`panic_on_link_down=1`).
6. **LuCI, SSH, RPC и административный доступ:**
   - `uhttpd` (`uhttpd.config`) слушает `:80` и самоподписанный `:443` (`px5g-mbedtls`, `redirect_https 0`), с `rfc1918_filter 1` и UBus/LuCI CGI.
   - `dropbear` (`dropbear.config`) включён с `PasswordAuth 'on'`, `RootPasswordAuth 'on'` на порту 22.
   - Патчи на `rpcd` / `uhttpd` / `luci` в форке отсутствуют; добавлен `luci-app-cpuclk` с RPCD ACL на чтение `/var/run/cpuclk` и запись UCI `cpuclk`.
7. **Firewall, `nftables`, NAT и изоляция:**
   - Штатный `firewall4 2025.03.17` + `nftables 1.1.6` на базе Linux 6.18.
   - При отключённом Hardware Flow Offloading (или на WAN PPPoE) фильтрация полностью контролируется `nftables`. При включении Hardware Flow Offloading на IPv4 LAN↔WAN возможен обход `nftables` через `WR-03`.
8. **Генерация случайных чисел (RNG) и ключей:**
   - В образе присутствуют `getrandom 2025.10.30`, `urandom-seed 3`, `urngd 2025.10.03` (jitter-энтропия в пространстве пользователя, критична на встроенном MIPS без аппаратного HWRNG) и `mbedtls`/`openssl`. На ранней загрузке до старта `urngd` энтропия минимальна, поэтому ключи WireGuard/HTTPS следует генерировать после полной загрузки системы (`uci`/после `urandom-seed`).
9. **Безопасность настроек по умолчанию (`04_defaults`):**
   - `root` при первом старте **не имеет пароля**.
   - Скрипт `04_defaults` сразу включает Wi-Fi 2.4G и 5G (`Cudy-XXXX` / `Cudy-XXXX-5G`) в режиме `sae-mixed` (WPA2/WPA3) с заводским `pin` из `bdinfo` (напечатан на наклейке снизу роутера). Необходимо немедленно задать пароль `root` после первой загрузки.
10. **Механизмы обновления и проверки подлинности:**
    - `sysupgrade` (`platform.sh`): `PART_NAME=firmware`, `REQUIRE_IMAGE_METADATA=1`, проверяет `fwtool`-метаданные (`cudy,wr1500`/`R76`), не проверяет криптографическую подпись (стандарт OpenWrt).
    - Загрузчик Cudy TFTP recovery **не проверяет криптографическую подпись** (`README.md:221`), опираясь только на заголовок `OEM_BOOT` и метаданные `metadata_version` (`rtl8197f.mk:25`).

---

## 5. Аппаратная совместимость и риск окирпичивания

1. **Разметка SPI-NOR Flash (16 MiB, [rtl8197fh_cudy_wr1500.dts](target/linux/realtek/dts/rtl8197fh_cudy_wr1500.dts)):**
   - `u-boot`: `0x000000..0x020000` (128 KiB, `read-only`)
   - `cfg`: `0x020000..0x030000` (64 KiB, `read-only`) — MAC (`macaddr_cfg_7`) и калибровка 5 ГГц (`cal_cfg_*`)
   - `bdinfo`: `0x030000..0x040000` (64 KiB, `read-only`) — заводские данные Cudy (DES-CBC + RSA)
   - `firmware`: `0x040000..0xfe0000` (**16 000 KiB** = 15.625 MiB, RW `denx,fit`/OpenWrt splitter)
   - `reserved`: `0xfe0000..0xff0000` (64 KiB, `read-only`)
   - `cpuclk`: `0xff0000..0x1000000` (64 KiB, RW `partition_cpuclk`)
2. **Сохранность заводских областей:** Все 4 критичных раздела (`u-boot`, `cfg`, `bdinfo`, `reserved`) помечены в DTS как `read-only`, никогда не затрагиваются при `sysupgrade` (`PART_NAME=firmware`) или через Cudy TFTP recovery (загрузчик пишет с `0x40000`). **Предостережение:** раздел `cpuclk` (`0xff0000`) в стоке назывался `backup` и содержал пустой JFFS2 (`README.md:212`).
3. **Формирование образов:**
   - `sysupgrade.bin`: `rt-loader` (LZMA ядро + DTB, заголовок `cs6c` `0x80a00000`, uImage 64 B) + SquashFS (блок 1024 KiB) + `fwtool` JSON.
   - `recovery.bin`: `127 KiB` нулей + `OEM_BOOT 00000000` (`0x1FC00`), дополнено нулями до `192 KiB` (`0x30000`) + `sysupgrade`-полезная нагрузка + `{"metadata_version": "1.1"}` (`rtl8197f.mk:27-36`). Проверено по локальному `recovery.bin` (размер 11 206 715 B).
4. **Совместимость с загрузчиком Cudy WR1500 V1.0 и TFTP Recovery:**
   - Загрузчик (Realtek v3.4.13) активируется удержанием Reset >5 с при включении (красно-синий LED), отвечает на `192.168.1.6:69` по порту **WAN**, принимает файл `recovery.bin`, отбрасывает первые 192 KiB (`0x30000`) и шьёт остаток с адреса флеша `0x40000`.
   - Замечание по скрипту `recovery_install.py`: ошибка в докстринге (`LAN` вместо `WAN`) и отсутствие фильтрации дубликатов ACK (см. `WR-16`).
5. **Возврат на заводскую прошивку Cudy 2.3.10:**
   - **Да, возможен и безопасен** через TFTP Recovery (`192.168.1.6` на WAN), так как `u-boot`, `cfg`, `bdinfo` и `reserved` остаются нетронутыми. Необходим именно recovery-формат образа Cudy (с заголовком под загрузчик начиная с отбрасываемых 192 KiB / `0x40000`), так как OpenWrt `sysupgrade` откажется принимать стоковый образ Cudy из-за проверки `metadata_version`. Перед первой прошивкой желательно сохранить `u-boot`, `cfg` и `bdinfo` (если есть доступ) или немедленно сделать их дамп из OpenWrt после первой загрузки.
6. **Частоты CPU, разгон и память:**
   - По умолчанию CPU работает на штатных **1000 МГц**. Разгон (1050–1200 МГц) не активирован без ручного выбора в LuCI (`System -> CPU clock`). Удержание WPS при подаче питания гарантированно сбрасывает частоту на 1000 МГц (логика битов `HW_STRAP` и GPIO readback исправлена в `300-05`).
   - Исправление `flush_cache` (`rt-loader`), `spi-realtek-spic.c` и `__GFP_NOMEMALLOC` в `rtw88` повышает устойчивость 128 МБ RAM и NOR Flash.
7. **Прерывание питания при обновлении:**
   - Поскольку загрузчик и калибровки не перезаписываются при прошивке `firmware` (`0x40000..`), отключение питания в ходе `sysupgrade` или TFTP-прошивки повредит только раздел `firmware` — **окирпичивание маловероятно**, устройство восстанавливается повторной заливкой `recovery.bin` через TFTP по кнопке Reset. Единичный сбой при записи сектора `cpuclk` (`0xff0000`) может лишь привести к игнорированию настройки разгона (откат к 1000 МГц).

---

## 6. Оценка сетевого функционала под целевой сценарий

**Целевой сценарий:** PPPoE на WAN + WireGuard-клиент к европейскому VPS + PBR (BY/RU ресурсы и выбранные домены/суффиксы/подсети напрямую без VPN, остальное через WireGuard) + строгий Kill Switch + защита от DNS/IPv6 утечек.

### 6.1. Что уже реализовано в образе из коробки (`.manifest`)
- **PPPoE:** `ppp 2.5.3-r2`, `ppp-mod-pppoe 2.5.3-r2`, `kmod-pppoe`, `luci-proto-ppp` — **встроены**.
- **WireGuard:** `kmod-wireguard 6.18.52-r1`, `wireguard-tools 1.0.20260223-r2`, `luci-proto-wireguard`, `kmod-crypto-lib-chacha20poly1305` — **встроены**.
- **Policy-Based Routing и Firewall:** `pbr 1.2.2-r20`, `luci-app-pbr`, `firewall4`, `nftables-json 1.1.6-r4`, `resolveip` — **встроены**.
- **DNS и IPv6:** `smartdns 46.1-r1`, `luci-app-smartdns`, `dnsmasq 2.93-r3` (**базовая** сборка!), `odhcp6c`, `odhcpd-ipv6only`, `kmod-nf-reject6`.

### 6.2. Критические технические выводы и узкие места для данного сценария (НЕ проверено на железе)

1. **Критическое ограничение `dnsmasq` без `nftset` для PBR по доменам/суффиксам:**
   - В релизе установлен пакет `dnsmasq - 2.93-r3` (не `dnsmasq-full`). Проверка [package/network/services/dnsmasq/Makefile](package/network/services/dnsmasq/Makefile) (строки `145–158`) доказывает, что флаг `-DHAVE_NFTSET` собирается **только** в варианте `dnsmasq-full`.
   - **Последствие:** штатная интеграция `pbr` с `dnsmasq.nftset` (динамическое наполнение nftables-сетов при DNS-запросах для маршрутизации по доменам и суффиксам `.by`, `.ru`, `cdn...`) **не заработает на базовом `dnsmasq`**. Необходимо либо доустановить `dnsmasq-full` (`apk add dnsmasq-full` / включить в сборку), либо настроить встроенный **`smartdns 46.1`** в связке с `nftset` + `pbr` (через `resolver_set` или пользовательские таблицы `nftables`), либо использовать `pbr` со статическим `resolveip` (который не ловит поддомены и быструю ротацию CDN).

2. **Kill Switch, PPPoE-реконнект, перезапуск firewall и отказ WireGuard:**
   - Сам пакет `pbr` лишь расставляет правила маршрутизации/`fwmark` и при падении интерфейса WireGuard (`wg0`) в зависимости от политики может делать fallback в таблицу `main` (WAN), если не настроен **строгий Kill Switch**!
   - Для **строгого выборочного Kill Switch** требуется на уровне **`firewall4` (`nftables`)** (на базе зоны `lan -> wan` или отдельного user chain в `/etc/nftables.d/`):
     - Разрешить выход напрямую в зону `wan` **только**: (а) самого эндпоинта VPN-сервера (порт UDP WireGuard к IP европейского VPS), (б) трафика к разрешённому списку/сету BY/RU IP-подсетей и доменному bypass-сету (по метке/сету nftables), (в) сервисного трафика PPPoE/DHCP/NTP.
     - Любой прочий трафик перенаправления (`forward lan -> wan`) **жёстко отбрасывать (`drop`/`reject`)**, разрешая для него только маршрут `lan -> vpn_zone` (интерфейс WireGuard). Тогда при падении туннеля `wg0`, перезапуске firewall или реконнекте PPPoE не-BY/RU трафик никогда не уйдёт в открытый WAN, а разрешённые BY/RU направления продолжат работать напрямую через `wan`.
   - **Важный нюанс реконнекта PPPoE (`netifd` + `wireguard`):** если endpoint VPS задан доменным именем, после переподключения PPPoE IP-адрес может перерезолвиться не сразу — рекомендуется задавать Endpoint VPS статическим IPv4 в конфиге WireGuard и использовать watchdog/keepalive (`PersistentKeepalive = 25`), чтобы при смене IP на PPPoE туннель мгновенно переустановился.

3. **Защита от DNS- и IPv6-утечек:**
   - **IPv6:** в прошивке включён IPv6 (`odhcp6c`, `odhcpd-ipv6only`, `luci-proto-ipv6`). Если провайдер по PPPoE выдает IPv6 (либо LAN-клиенты имеют ULA + DNSv6), а WireGuard-туннель настроен только по IPv4 (`0.0.0.0/0` без `::/0`), браузеры по Happy Eyeballs пойдут в сеть через WAN по IPv6 в обход VPN! Для исключения IPv6-утечек нужно либо маршрутизировать `::/0` внутрь WireGuard, либо полностью отключить IPv6 на WAN/LAN (`delegate '0'`, отключить RA/DHCPv6 и блокировать `forward` по `meta nfproto ipv6` в `wan` в `nftables`).
   - **DNS:** необходимо принудительно завернуть (DNAT/redirect в `firewall4`) все клиентские запросы к `UDP/TCP 53` на роутер (и блокировать прямые `DoT 853` / известные публичные DoH-серверы при желании), а резолвинг на самом роутере направлять раздельно: BY/RU домены — через резолвер провайдера/прямой DoH/SmartDNS через WAN, прочие запросы — через DNS внутри WireGuard-туннеля (иначе все DNS-имена утекут к провайдеру в РБ/РФ).

4. **Влияние Software / Hardware Flow Offloading (`rtl8197f_nat.c`):**
   - **Hardware flow offloading (`rtl8197f_nat`):** наш патч (коммит `2bc5b4bacf`) явно отклоняет `FLOW_DISSECTOR_KEY_PPPOE`, да и сама архитектура чипа не ускоряет PPPoE или WireGuard. Если же WAN работает без PPPoE (DHCP/Static), HW offload **опасен** для строгого Kill Switch и PBR (см. `WR-03`). **Вердикт для данного сценария: Hardware Flow Offloading должен быть ВЫКЛЮЧЕН.**
   - **Software flow offloading (`kmod-nf-flow`):** ускоряет установленные (`ESTABLISHED`) соединения ядра, но обходит повторную проверку правил `nftables` до истечения сессии! При переключении туннеля или обновлении bypass-сетов старые уже установленные TCP/UDP потоки могут продолжать течь по старому пути, пока не будут сброшены через `conntrack -F` или таймаут; кроме того, bypass `nftables` на уровне flowtable опасен, если Kill Switch реализован после маршрутизации без привязки к `oifname`. Безопаснее на старте отладки отключить и SW offload, а затем тестировать его с проверкой поведения Kill Switch.

5. **Ограничения доменной классификации (CDN, shared IP, DoH, DNS-кеш):**
   - **Shared IP / CDN (Cloudflare, Akamai, AWS, Yandex/VK Cloud):** если один IP-адрес хостит одновременно прямой белорусский/российский сайт и сторонний ресурс (либо домен-зеркало), маршрутизация по IP-сету (`nftset`) пропустит либо заблокирует оба на основе первого совпадения.
   - **DoH / DoT на клиентах (браузеры/iOS/Android Private DNS):** если клиент обходит DNS роутера через DoH/DoT, роутер не увидит DNS-запрос и не добавит IP в `nftset` -> трафик пойдёт по маршруту по умолчанию (через VPN в этом сценарии безопасно для утечек, но "прямой" BY/RU сайт пойдёт через VPN или сломается антибот-проверкой).
   - **TTL / DNS Cache:** при расхождении TTL кеша DNS на клиенте и таймаута элементов `nftset` на роутере IP-адрес может исчезнуть из сета раньше, чем истечёт у клиента (решение — выставлять минимальный timeout `nftset` с запасом, например 1–24 часа, или использовать статические префиксы ASN/IP для стабильных банков/гос./банковских сервисов РБ/РФ).

6. **Оценка производительности на MIPS 24Kc (1 ГГц, 1 ядро, 128 МБ RAM):**
   - **PPPoE + WireGuard (ChaCha20-Poly1305):** на одноядерном MIPS 24Kc 1000 МГц без векторных инструкций (AES/NEON) программный WireGuard + PPPoE инкапсуляция обычно ограничены пропускной способностью порядка **80–150 Мбит/с** (оценка ориентировочная, зависит от размера пакетов и параллельной нагрузки Wi-Fi — **не измерялось на железе!**). Одновременный Wi-Fi трафик 5 ГГц отбирает CPU на `mac80211`/`rtw89`. Для домашнего тарифа ~100 Мбит/с ресурса достаточно; на тарифах 300–1000 Мбит/с одно ядро станет узким местом для VPN-трафика.

---

## 7. Сборка и артефакты

- **Итоговый commit SHA ветки `audit/firmware-hardening` (до добавления самого отчёта):** `1340039fb9` (финальный коммит кода — `f909b6092f`).
- **Версии toolchain и зависимостей (по `.manifest` релиза `wr1500-2026.09.28-17.40-snapshot`):**
  - `gcc`: `14.4.0` (`libgcc1 14.4.0-r5`), `musl libc 1.2.6-r5`, `apk-mbedtls 3.0.5-r4`, `linux 6.18.52`, фиды зафиксированы в [feeds.buildinfo](../release_artifacts/feeds.buildinfo).
- **Конфигурация и инструкция воспроизводимой сборки:** подробно изложена в [`audit/18_BUILD_GUIDE.md`](audit/18_BUILD_GUIDE.md) на базе официального контейнера `.devcontainer/ci-env/devcontainer.json` (`ghcr.io/openwrt/buildbot/buildworker-v3.8.0:v9`).
- **Результаты компиляции в текущей сессии:** **НЕ ВЫПОЛНЯЛАСЬ.** На данном хосте Windows демон Docker Desktop (`npipe:////./pipe/dockerDesktopLinuxEngine`) не запущен, а кросс-компилятор `mipsel-openwrt-linux-gcc` и `quilt` отсутствуют. Предупреждения/ошибки компилятора не наблюдались и не могут быть заявлены.
- **Собранные в данной сессии образы:** новых образов не собиралось.
- **Проверенные бинарные артефакты исходного релиза `wr1500-2026.09.28-17.40-snapshot` (`profiles.json` и `sha256sums`):**
  - `openwrt-wr1500-2026.09.28-17.40-snapshot-realtek-rtl8197f-cudy_wr1500-initramfs-kernel.bin` — **10 412 363** байт, SHA-256 `8c485cacfeafef505a412b6e878ef7ce39f836bfb35541a4f4ad24ecd97faf87`
  - `openwrt-wr1500-2026.09.28-17.40-snapshot-realtek-rtl8197f-cudy_wr1500-squashfs-sysupgrade.bin` — **11 010 348** байт, SHA-256 `eb956bc5249f1b1f744f92c702195083386d4b33407954477fb23a2420286b97`
  - `openwrt-wr1500-2026.09.28-17.40-snapshot-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin` (идентичен локальному `C:\programming\WR1500\recovery.bin`) — **11 206 715** байт, SHA-256 `ab3c8edb617efdbcd36e1bd67ded4f802698b952939f1f08bda7053572db9b2c`
- **Список встроенных пакетов:** полностью зафиксирован в [`release_artifacts/openwrt-wr1500-2026.09.28-17.40-snapshot-realtek-rtl8197f-cudy_wr1500.manifest`](../release_artifacts/openwrt-wr1500-2026.09.28-17.40-snapshot-realtek-rtl8197f-cudy_wr1500.manifest) (232 пакета, включая `kernel`, `kmod-rtw88-8197ge`, `kmod-rtw89-8852ce`, `rtw8832br-firmware`, `rtw8197g-firmware`, `kmod-dsa-rtl8365mb`, `kmod-wireguard`, `pbr`, `smartdns`, `firewall4`, `luci`).
- **Оценка оставшегося места во flash:** раздел `firmware` = `16 384 000` байт (`16000 KiB`). При размере `sysupgrade.bin` ≈ `11.01 МБ` (~10.50 MiB) остаётся около **~5.1 MiB** свободного места под перезаписываемый JFFS2 `overlay` (`rootfs_data`). Запас достаточен даже при добавлении `dnsmasq-full` и `CONFIG_KERNEL_KALLSYMS=y`.
- **Соответствие бинарных образов исходному коду:** в `wr1500-2026.09.28-17.40-snapshot` образы соответствуют `main @ 72e80657cd`, за исключением `luci-theme-proton2025` (пришедшего из внерепозиторного `/home/tdrk/openwrt/stock/custom-feed`). Для исправленной ветки `audit/firmware-hardening` пересборка обязательна.

---

## 8. Тестирование

| Тип проверки | Команда / Метод | Фактический результат и фрагмент вывода | Ограничения |
|---|---|---|---|
| **Ручной глубокий аудит кода** | Инспекция всех 93 изменённых файлов и диффа vs OpenWrt `r36593` (с участием 3 исследовательских субагентов и перекрёстной проверкой) | Выявлены и зафиксированы WR-01..WR-16; опровергнуты 3 гипотезы (FP-01..FP-03) | Зависит от полноты статической трассировки |
| **Проверка структуры unified diff всех патчей** | `python .../scratch/verify_repo.py` (выполнен после финальных коммитов) | `PATCH_CHECK: scanned=148 errors=0` (все 148 `.patch` файлов в `rtl/`, `subsys/393`, `patches-6.18/` с точными счётчиками и смещениями `@@`) | Не заменяет реальный `quilt push` на дереве Linux 6.18.52 / mac80211 7.2 |
| **Синтаксис Python (`py_compile`)** | `verify_repo.py` (`py_compile.compile`) | `PY_COMPILE OK` для `scripts/realtek-cvimg.py` и `recovery_install.py` | Нет запуска реального TFTP recovery |
| **Юнит-тест генератора заголовков `realtek-cvimg.py`** | `python scripts/realtek-cvimg.py --signature cs6c --start-addr 0x80a00000 --burn-addr 0x80a00000 <in> <out>` (невыровненный ввод 1026 B) | `CVIMG_TEST: sig=b'cs6c' addr=0x80a00000 burn=0x80a00000 flen=1028 body_len=1028 cksum16=0x0000` | Тест на синтетическом вводе |
| **Синтаксис POSIX sh (`sh -n`)** | `C:\Program Files\Git\bin\sh.exe -n <script>` | `SH_SYNTAX OK` для `cpuclk`, `02_network`, `04_defaults`, `platform.sh`, `tftp.sh`, `release.sh` | Не заменяет запуск в `ash` BusyBox на целевом устройстве или `shellcheck` |
| **Проверка `recovery.bin` и `packages.tdrk.dev`** | `Get-FileHash`, разбор заголовков `recovery.bin` и `custom/packages.adb` / `.apk` | SHA-256 `ab3c8edb...` подтверждён; `OEM_BOOT` на `0x1FC00`, `uImage` `0x30000`, `hsqs` `0x300000`; ECDSA DER в `packages.adb` подтверждена | — |
| **Статический анализ (`cppcheck`/`clang`/`shellcheck`), `fuzzing`, интеграционные и нагрузочные сетевые/аппаратные тесты** | **НЕ ПРОВОДИЛИСЬ** | Инструменты C/shell анализа, кросс-компилятор MIPS и физическое устройство отсутствуют на данном хосте | Обязательно к выполнению перед продом |

---

## 9. Незакрытые проблемы и чеклист проверок

### Неисправленные уязвимости, риски и непроверенные гипотезы
1. **`WR-03` (High):** обход `firewall4` / `conntrack` в аппаратном outbound NAPT и `ROUTE_PROCESS_ARP` (`rtl8197f_nat.c`).
2. **`WR-11` (Medium):** отсутствующий `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y` и `CONFIG_KERNEL_KALLSYMS=y` в конфиге сборки.
3. **`WR-12` (Medium):** слишком широкий пропуск спецсимволов в ключах JSON в `010-jshn`.
4. **`WR-13` (Medium):** `panic_on_link_down=1` по умолчанию в `pcie-realtek.c`.
5. **`WR-14` (Medium):** зависимость оригинального `.config` от недоступного в git `custom-feed`.
6. **`WR-15` (Low–Medium):** неполная очистка `bc_buf` и лимит 1 кадр/STA в `393` (`purge_old_ps_buffers`), мелкая утечка при `ieee80211-freq-limit` в `101`.
7. **Отсутствие `dnsmasq-full` (`-DHAVE_NFTSET`)** в дефолтном наборе пакетов для доменного PBR (требует замены на `dnsmasq-full` или настройки `smartdns`).
8. **Непроверенная сборка `quilt` + GCC 14.4 (`6.18.52`)** всех наших 7 коммитов на ветке `audit/firmware-hardening`.

### Обязательные проверки ПЕРЕД первой прошивкой
1. Собрать чистый образ из ветки `audit/firmware-hardening` в Linux/Docker (`audit/18_BUILD_GUIDE.md`), убедившись в отсутствии ошибок `quilt` и компилятора (убрав невоспроизводимый `custom-feed` или заменив на стандартную тему, добавив `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y`, `CONFIG_KERNEL_KALLSYMS=y` и при необходимости `CONFIG_PACKAGE_dnsmasq-full=y`).
2. Перепроверить итоговый размер `squashfs-sysupgrade.bin` (< 15.6 MiB) и `sha256sums`.
3. Скачать оригинальный образ восстановления **Cudy WR1500 V1.0 (EU) 2.3.10** на случай отката через TFTP (`192.168.1.6`, порт WAN).
4. Сохранить резервный скрипт/конфиг отключения аппаратного offload при сценарии WireGuard + Kill Switch.

### Обязательные проверки ПОСЛЕ первой загрузки (подробнее в `audit/17_HARDWARE_VALIDATION_PLAN.md`)
1. Немедленно задать надёжный пароль `root` и при необходимости сменить заводской Wi-Fi пароль.
2. Снять дампы `/dev/mtd0` (`u-boot`), `/dev/mtd1` (`cfg`), `/dev/mtd2` (`bdinfo`), `/dev/mtd4` (`reserved`) и скачать с роутера.
3. Проверить `dmesg`, `cudy-bdinfo-read -i /dev/mtd2`, отсутствие таймаутов `rtl8197f_eth` и стабильность 5 ГГц RX под нагрузкой (`iperf3` + `rx_tag_late`/`rx_tag_dropped`), а также `ps_buffer` в `debugfs` при спящих клиентах.
4. Проверить работу WPS failsafe (1000 МГц) при удержании WPS на старте.
5. Для целевого сценария (PPPoE + WireGuard + PBR + Kill Switch): проверить с `tcpdump` на `wan`/`pppoe-wan`, что при разрыве `wg0`, перезапуске firewall и реконнекте PPPoE ни IPv4, ни IPv6, ни DNS-запросы в зарубежные домены не утекают в открытый WAN, а разрешённые BY/RU направления остаются доступны.

---

## 10. Итоговый вердикт

### Статус: **CONDITIONAL GO** *(только для ветки `audit/firmware-hardening` при строгом выполнении обязательных условий ниже; для исходного `main @ 72e80657cd` и готового релиза `wr1500-2026.09.28-17.40-snapshot` без патчей — **NO-GO** для 24/7 эксплуатации)*

### Обоснование
- В исходном коде проекта обнаружен критический дефект остановки RX-кольца 5 ГГц (`WR-01`), гонка с переполнением учёта памяти PS-буфера (`WR-02`), блокировки UART-консоли (`WR-04`), OOB/deadlock-ошибки в драйвере Ethernet (`WR-06`) и слияние L3-интерфейсов в HW NAT (`WR-05`).
- Все перечисленные программные ошибки локализованы и исправлены на ветке `audit/firmware-hardening`. Однако, поскольку на текущем хосте Windows не было возможности провести реальную кросс-компиляцию Linux 6.18.52 и стендовое тестирование на Cudy WR1500 V1.0, выпуск в эксплуатацию **невозможен** без обязательной сборки (`audit/18_BUILD_GUIDE.md`), включения `CC_STACKPROTECTOR_STRONG` + `KALLSYMS`, исключения `Hardware flow offloading` в сценариях с Kill Switch / гостевым VLAN, решения вопроса `dnsmasq-full`/`smartdns` для доменного PBR и прохождения полевых тестов на устройстве (`audit/17_HARDWARE_VALIDATION_PLAN.md`).

### Матрица оценок и уверенности

| Критерий | Оценка | Уровень уверенности | Основание |
|---|---|---|---|
| **Безопасность** | **Удовлетворительно (с оговорками)** — исправлены баги памяти/изоляции в драйверах, но сохраняются `WR-03` (ASIC HW NAPT), `WR-11` (StackProtector off) и `WR-12` (`jshn`) | **Высокая** (по исходному коду); **Средняя** (по сторонним CVE без живого сканирования) | Прямой анализ `rtl8197f_eth/nat`, `config.buildinfo`, `010-jshn`, `packages.adb`, `board.d/04_defaults` |
| **Стабильность (после патчей)** | **Потенциально высокая, не подтверждена запуском** — критические причины падений (`WR-01`, `WR-02`, `WR-04`, `WR-06`) устранены в коде | **Средне-высокая** (теория и проверка diff); **Низкая** (нет реального uptime без компиляции и железа) | Трассировка `128`, `393`, `110`, `114`, `122`, `rtl8197f_eth.c`; блокер сборки на Windows |
| **Аппаратная совместимость** | **Высокая** — точное совпадение с WR1500 V1.0 по SoC, PHY/DSA, калибровкам `cfg`, MTD-разметке и формату `OEM_BOOT` recovery | **Высокая** | Сверка `rtl8197fh_cudy_wr1500.dts`, `rtl8197f.mk`, `recovery.bin`, `rt-loader`, `README.md` |
| **Готовность к повседневной эксплуатации (PPPoE + WG + PBR)** | **Условно готова после донастройки** — требует пересборки с нашими фиксами, добавления `dnsmasq-full` (или настройки `smartdns`), отключения HW offload и строгого Kill Switch в `nftables` + теста на железе | **Высокая** | Подтверждено по `.manifest` + `dnsmasq/Makefile` (`-DHAVE_NFTSET` отсутствует) + `rtl8197f_nat.c` |
