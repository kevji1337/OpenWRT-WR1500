# 07. Аудит ядра Linux (6.18.52)

## 1. Общие характеристики модификаций ядра

Ветка `main` поверх OpenWrt `r36593` (`220866c5cf`) использует ядро Linux **6.18.52** для архитектуры `mipsel` (`24Kc`, `CONFIG_CPU_LITTLE_ENDIAN=y`, `CONFIG_DMA_NONCOHERENT=y`, `CONFIG_HZ=250`, `CONFIG_IRQ_FORCED_THREADING=y`). Кастомный код ядра сосредоточен в `target/linux/realtek/{patches-6.18,files-6.18,dts}` и `target/linux/generic/files/drivers/net/phy/`.

## 2. Критические и серьёзные находки в коде ядра

### 2.1. `rtl8197f_eth.c`: OOB-чтение заголовков, клонированные `sk_buff` и deadlock в NAPI

1. **Чтение заголовков за пределами `skb_headlen()` и знаковый underflow в `rtl8197f_eth_tx_offload()`:**
   - **Путь исполнения:** `rtl8197f_eth_xmit()` → `rtl8197f_eth_tx_offload()`.
   - **Проблема:**
     - Чтение `((struct ethhdr *)skb->data)->h_proto` и `vlan_ethhdr` производилось без проверки `skb_headlen(skb) < ETH_HLEN` / `< VLAN_ETH_HLEN`.
     - `skb_checksum_start_offset(skb)` возвращает `int` (может быть отрицательным при некорректном `csum_start`), который сохранялся в `unsigned int l4`, вызывая целочисленное переполнение при проверке `l4 + sizeof(struct udphdr) <= skb_headlen(skb)`.
     - Для IPv4/IPv6 не проверялось `l3 + sizeof(struct iphdr) <= skb_headlen(skb)` / `iph->ihl >= 5` перед разыменованием `iph->ihl`.
     - Для GSO/TSO (TCP) проверялся только размер `sizeof(struct udphdr)` (8 байт) вместо `sizeof(struct tcphdr)` (20 байт), а вычисление `skb->len - l4 - th->doff * 4` не защищалось от `th->doff < 5` или выхода за `skb->len`.
   - **Статус:** **ИСПРАВЛЕНО** в коммите [`b96e828b65`](../target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_eth.c).

2. **Порча разделяемых буферов в `rtl8197f_eth_dsa_untag()`:**
   - Функция вызывала `memmove(skb->data + RTL8197F_ETH_DSA_TAG_LEN, skb->data, 2 * ETH_ALEN)` без `skb_ensure_writable()`, что при клонированном `skb` портит общий линейный буфер.
   - **Статус:** **ИСПРАВЛЕНО** (`skb_ensure_writable()` добавлен до `memmove()`, проверка `*ports` вынесена раньше).

3. **Отсутствие `synchronize_irq()` и двойной `napi_disable()` deadlock:**
   - В `rtl8197f_eth_stop()` отсутствовал вызов `synchronize_irq(ndev->irq)` перед `napi_disable()` и освобождением колец DMA.
   - При сбое `rtl8197f_eth_open()` (например, `-ENOMEM` при аллокации колец) внутри `rtl8197f_eth_reset_work()` или `rtl8197f_eth_set_ringparam()` флаг `IFF_UP` на интерфейсе оставался установленным; последующий `ndo_stop` (`ip link set down`) повторно вызывал `napi_disable(&eth->napi)` и навсегда вешал поток с удерживаемым `rtnl_lock()`.
   - **Статус:** **ИСПРАВЛЕНО** (`synchronize_irq(ndev->irq)` + идемпотентность через `eth->opened`).

### 2.2. `300-05-realtek-rtl8197f-apply-the-CPU-clock-stored-in-flash.patch`: барьеры MMIO и биты HW_STRAP

- **Путь исполнения:** ранняя инициализация таймеров `realtek_measure_hpt_freq()` → `rtl8197f_set_cpu_clock()`.
- **Проблемы:**
  1. В `rtl8197f_failsafe_held()` сразу после сброса бита направления GPIO (`base + 0x8`) выполнялось чтение `base + 0xc` без сброса posted-записи шины (`__raw_readl` + `__sync()`).
  2. В `rtl8197f_switch_cpu_clock()` при обновлении `RTL8197F_HW_STRAP` и `PLL1` перед инструкцией `wait` выполнялся только `ehb`, без `sync` для завершения транзакций памяти/MMIO до останова конвейера.
  3. Маска `RTL8197F_HW_STRAP` не сбрасывала `BIT(14)` (режим 200 МГц в `rtl8197f_cpu_freq()` из `300-04`), а проверка пропуска в `rtl8197f_set_cpu_clock()` не проверяла `BIT(14)` и биты делителя `GENMASK(20, 19)`.
- **Статус:** **ИСПРАВЛЕНО** в коммите [`c918be0134`](../target/linux/realtek/patches-6.18/300-05-realtek-rtl8197f-apply-the-CPU-clock-stored-in-flash.patch).

### 2.3. `pcie-realtek.c`: `panic_on_link_down=1` по умолчанию

- В файле `target/linux/realtek/files-6.18/drivers/pci/controller/pcie-realtek.c` параметр модуля `panic_on_link_down` установлен в `true` по умолчанию.
- После `RTPCIE_LINK_DOWN_CHECKS` (3 секунды подряд) при сбое линка PCIe ядро вызывает `panic("%s: link down, LTSSM %#x\n")` и уходит в перезагрузку (watchdog/reboot), вместо попытки программного восстановления или отключения 5 ГГц радио с сохранением маршрутизации WAN/LAN и 2.4 ГГц.
- **Решение:** зафиксировано как **архитектурный/аппаратный риск** (`14_REMEDIATION_PLAN.md`): оставлено как есть без самовольного отключения, так как для RTL8832BR без аппаратного link-recovery переинициализация PCIe на этом SoC может оставлять контроллер в висячем состоянии; рекомендуется тестирование на железе с `pcie_realtek.panic_on_link_down=0`.

### 2.4. Проверенные компоненты без подтверждённых дефектов ядра

- **`rtl819x_wdt.c`:** корректно регистрирует watchdog через `devm_watchdog_register_device`, использует `WDT_MAX_TIMEOUT` и корректное переключение тактирования/делителя.
- **`ramoops@7000000` (`rtl8197fh_cudy_wr1500.dts`):** размещён по адресу `0x7000000` (`0x28000` = 160 КБ), ниже области перезаписи загрузчика и `rt-loader` (при образах до 15 МБ).
- **`rtl8197f_nat.c` (`flow_block_cb_remove`):** первоначальная гипотеза о порче списка `f->cb_list` опровергнута проверкой кода ядра (`flow_block_cb_remove()` использует `list_move(&block_cb->list, ...)`, а драйвер использует `block_cb->driver_list`).
- **PCIe / PHY / IRQ / GPIO (`rtl8197f.dtsi`, `308`, `320`, `321`):** адреса регистров, IRQ и pinmux соответствуют платформе RTL8197F и загрузчику `rt-loader`.
