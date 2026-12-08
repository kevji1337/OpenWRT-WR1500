# 14. План исправлений (Remediation Plan)

## 1. Реализованные исправления (ветка `audit/firmware-hardening`)

Все безопасные, однозначно подтверждённые и не требующие переделки аппаратной модели исправления внедрены в виде логических коммитов на локальной ветке `audit/firmware-hardening` (подробности в [`15_IMPLEMENTED_FIXES.md`](15_IMPLEMENTED_FIXES.md)):
1. **Ethernet (`rtl8197f_eth.c`):** границы `skb_headlen`/`skb->len` в `tx_offload()`, `skb_ensure_writable()` в `dsa_untag()`, `synchronize_irq()` и `eth->opened` в `stop()`/`open()`.
2. **NAT (`rtl8197f_nat.c`):** ключ `(ifindex, mac)` для `nat_netif_get()`, отказ от CVLAN/PPPoE, выравнивание ETH mangle.
3. **Wi-Fi 5 ГГц (`rtw89` + `realtek.mk`):** исправление stall RX-кольца и кеша в `128`, порядок `cancel_*work` в `122`, `ieee80211_free_txskb` в `124`, обновление HW DFS при смене региона в `105`, зависимость `rtw8832br-firmware`.
4. **Wi-Fi 2.4 ГГц (`rtw88`):** `dev_warn_ratelimited()` и `rtw_unregister_hw()` в `110`, `__GFP_NOMEMALLOC` в `114`.
5. **mac80211 PS buffer (`393`):** синхронизация `purge_old_ps_buffers()` под `sta->ps_lock`, перевод счётчиков на `atomic_t`.
6. **SPIC, загрузчик, разгон и `bdinfo`:** исправления `spi-realtek-spic.c`, `rt-loader/src/memory.c`, `300-05`, `init.d/cpuclk`, `cudy-bdinfo-read.c`.

## 2. Рекомендации по отложенным и архитектурным пунктам (требуют тестирования на железе или решения владельца)

### P1 (Перед следующим релизом)
1. **Включить защиту стека ядра и символы отладки в релизной конфигурации:**
   - Добавить `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y` и `CONFIG_KERNEL_KALLSYMS=y` (или проверить на реальной нагрузке отсутствие заметного падения throughput).
2. **Ограничить применение аппаратного NAT offload в мульти-сегментных конфигурациях (WR-03):**
   - Из-за аппаратной архитектуры outbound NAPT и `ROUTE_PROCESS_ARP` в RTL8197F для конфигураций с изолированным гостевым/IoT сегментом рекомендуется:
     - либо подключать в `flowtable` только интерфейсы с одинаковой политикой доверия (`lan` + `wan`, исключая `guest`),
     - либо документировать в `README.md`, что при включении `Hardware flow offloading` (`firewall4`) гостевые подсети/межзоновая фильтрация должны исключаться из offload,
     - (перспективно для `rtl8197f_nat.c`): при наличии публичного datasheet switch core RTL8197F исследовать, возможно ли отключение `ROUTE_PROCESS_ARP` для транзитного трафика и строгий 5-tuple match для outbound NAPT.
3. **Зафиксировать рецепт `luci-theme-proton2025` и `config.buildinfo` в git:**
   - Добавить `custom-feed` (или конкретный `PKG_SOURCE_URL` + `PKG_HASH` темы) и эталонный `diffconfig` в репозиторий, чтобы любой мог воспроизвести сборку без `packages.tdrk.dev`.

### P2 (Среднесрочные улучшения после стендовых проверок)
1. **Уточнить белый список символов в `010-jshn-keep-key-names-when-loading-JSON.patch`:**
   - Разрешить в `write_key_string()` только безопасный набор `isalnum((unsigned char)*key) || *key == '-' || *key == '_' || *key == '.' || *key == ':'`, заменяя прочие на `'_'` (удовлетворяет `phy0-ap0` и исключает shell-метасимволы).
2. **Проверить `pcie_realtek.panic_on_link_down=0` на физическом устройстве:**
   - Убедиться, при каком сценарии 8832BR роняет PCIe-линк, и можно ли ограничиться перезапуском PCIe/драйвера вместо паники всего маршрутизатора.
3. **Улучшить `recovery_install.py` в ветке `docs`:**
   - Исправить противоречие LAN/WAN в тексте справки, игнорировать дубликаты `ACK` без повторной отправки `DATA`, проверять верхний предел размера образа (`16000 * 1024`).
4. **Очистка PS-буфера в `393` (`purge_old_ps_buffers`):**
   - При массовом сне десятков клиентов рассмотреть цикл вытеснения до достижения порога `bytes_limit`, включая проверку `bc_buf`.
