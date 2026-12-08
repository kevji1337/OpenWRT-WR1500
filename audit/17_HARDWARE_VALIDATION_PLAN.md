# 17. План проверки на физическом устройстве (Hardware Validation Plan — Cudy WR1500 V1.0)

> **Важно:** Перед началом тестирования сделайте полный дамп заводских разделов `u-boot`, `cfg`, `bdinfo`, `reserved` через SSH (`cat /dev/mtdX > /tmp/mtdX.bin`) и сохраните их на внешнем носителе. Наличие оригинального `recovery.bin` (или TFTP-сервера с UART-консолью 38400 8N1) обязательно для отката.

## 1. Базовая проверка загрузки и целостности разделов (UART + SSH)

1. Прошить собранный образ из ветки `audit/firmware-hardening` через `sysupgrade -n` (или recovery) и снять полный лог UART (`console=ttyS0,38400`).
2. Проверить в логе загрузки:
   - Запуск `rt-loader`: корректная декомпрессия ядра и отсутствие артефактов кеша (`flush_cache`).
   - Определение частоты CPU (`rtl8197f_cpu_freq`: `1000MHz`).
   - Разметку `/proc/mtd`: наличие `u-boot`, `cfg`, `bdinfo`, `firmware`, `reserved`, `cpuclk` с верными смещениями и флагами `RO`.
   - Работу watchdog (`rtl819x_wdt`), отсутствие ложных срабатываний `pcie-realtek` link down.
   - Корректное чтение `cudy-bdinfo-read -i /dev/mtd2` (вывод всех полей без потери `BDINFO_END`, корректный код страны и дефолтный PIN в `/etc/board.json` / UCI `wireless`).

## 2. Тестирование Ethernet, DSA (RTL8367RB-VC) и Hardware NAT (`rtl8197f_eth` / `rtl8197f_nat`)

1. **Изоляция портов LAN/WAN (`725`–`727`, `rtl8197f_eth_dsa_untag`):**
   - Подключить два хоста в `lan1`/`lan2` и внешний источник трафика в `wan`; убедиться, что до загрузки моста/правил трафик `wan ↔ lan` строго фильтруется `nftables`.
   - Подать фреймы с клонированными `skb` (например, мост с `mirror` / `tcpdump` на `eth0` и `lan1..lan3`) и проверить отсутствие порчи L2-заголовков при `dsa_untag`.
2. **TX/TSO/CSUM Offload (`rtl8197f_eth_tx_offload`):**
   - Прогнать `iperf3` TCP/UDP (включая 802.1Q VLAN тегированный трафик IPv4/IPv6 и фрагментированные/нелинейные пакеты); проверить счётчики `ethtool -S eth0` (`tx_csum_offload`, `tx_tso`, отсутствие `tx_timeout`).
   - Ввести стресс-перезапуск интерфейса (`ip link set eth0 down/up`, `ethtool -G eth0 rx 64` -> `256`) при нагрузке; убедиться в отсутствии зависания RTNL/NAPI (`eth->opened` + `synchronize_irq`).
3. **Аппаратный NAPT и многоинтерфейсная изоляция (`rtl8197f_nat`):**
   - Включить `Software + Hardware flow offloading` в `firewall4`; замерить LAN↔WAN скорость (`iperf3` multi-stream) и убедиться в снижении загрузки CPU (`top` / `mpstat`).
   - Проверить PPPoE на WAN (если используется): поток PPPoE не должен попадать в `rtl8197f_nat` (`FLOW_DISSECTOR_KEY_PPPOE` отклонён -> работает программный fast-path/slow-path без обрыва).
   - Проверить гостевой VLAN / второй мост (`br-guest`, при необходимости с тем же MAC) — убедиться по таблицам `debugfs` SWCORE и изоляции трафика, что гостевой трафик **не** получает доступ к основной подсети LAN и не объединяется в общий `NAT_VID`.

## 3. Тестирование Wi-Fi 2.4 ГГц (`rtw88`), 5 ГГц (`rtw89`) и `mac80211` PS-буфера

1. **Стабильность RX на 5 ГГц (`128`, `124`, `122`):**
   - Запустить длительный двунаправленный трафик (`iperf3` на 30–60 минут + смешанный ICMP/UDP/TCP с 3–5 клиентами).
   - Следить за `dmesg` и счётчиками `rx_tag_late` / `rx_tag_dropped`: убедиться, что при возникновении поздних RX-тегов кольцо RX не «замерзает» (`RX stall` отсутствует), а `dmesg` не затопляет UART.
   - Выполнить 20 циклов `wifi down && wifi up` / смены каналов без паники ядра и подвисаний `txq_work`.
2. **DFS (`105`):**
   - Установить канал DFS (например, 52 или 100 в поддерживаемой стране CA/EU/RU), дождаться завершения CAC (`iw dev phy1-ap0 info` / `hostapd_cli status`).
   - Вручную переключить регуляторный домен во время работы (`iw reg set ...`) и проверить через debugfs, что состояние `rpt_en` и `R_AX_DFS_CFG0` обновилось корректно; протестировать `simulate_radar`.
3. **2.4 ГГц (`110`, `114`) и работа с низким запасом RAM (`393`):**
   - Прогнать параллельно 2.4 ГГц + 5 ГГц нагрузку, проверяя `/sys/kernel/debug/ieee80211/phy*/ps_buffer/{bytes,dropped,purged,expired}` при подключении спящих IoT/смартфон-клиентов (WMM Power Save).
   - Убедиться, что счётчик `bytes` никогда не становится отрицательным/огромным (признак underflow `atomic_t`), а свободная память (`/proc/meminfo` `MemAvailable`) стабильна в течение 24 часов без OOM killer.

## 4. Тестирование `spi-realtek-spic`, `cpuclk` и безопасности

1. **Flash RW (`spi-realtek-spic`) и `cpuclk` (`300-05`, `/etc/init.d/cpuclk`):**
   - Проверить запись конфигурации UCI (`uci commit` / перезапись overlay), проверить отсутствие ошибок SPI в `dmesg`.
   - Тестирование переключения частоты: задать `1050` МГц через LuCI (`luci-app-cpuclk`) -> перезагрузка -> убедиться по `dmesg` (`CPU frequency from the strap register: 1050MHz`) и `/var/run/cpuclk`.
   - **Failsafe-тест:** зажать кнопку WPS при подаче питания -> убедиться в `dmesg` наличии `CPU clock: failsafe key held` и откате частоты на штатные `1000 MHz`. По окончании тестов вернуть штатную частоту `1000 MHz`.
2. **Watchdog & `ramoops`:**
   - Убедиться, что `/sys/fs/pstore` смонтирован (при наличии тестовой перезагрузки watchdog сохраняется в `ramoops@7000000`).
