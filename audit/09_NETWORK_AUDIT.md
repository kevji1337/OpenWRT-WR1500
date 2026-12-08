# 09. Аудит сетевой подсистемы (Ethernet, DSA, Hardware NAT)

## 1. Архитектура тракта пакетов на Cudy WR1500 V1.0

```
[LAN1..3, WAN (RTL8367RB-VC)]
        │  RGMII (1000M FD, 4-byte Realtek short CPU tag)
        ▼
[SoC Switch Core Port 0] ──► [Hardware NAPT / Route Engine (rtl8197f_nat.c)]
        │                                    │
        ▼ (CPU Port 6, miss / slow path)     │ (L3/L4 NAPT hit -> fast bypass)
[rtl8197f_eth NIC DMA] ◄─────────────────────┘
        │
        ▼ (NAPI -> DSA rtl8365mb -> netifd / bridge / nftables)
[Linux Network Stack]
```

## 2. Аудит DSA и внешнего коммутатора RTL8367RB-VC (`rtl8365mb` / `rtl8367b`)

Проверены кастомные патчи DSA:
- `719-net-dsa-rtl8365mb-realtek-smi-add-RTL8367D.patch`
- `725-net-dsa-rtl8365mb-leave-unused-ports-enabled-when-hardware-.patch`
- `726-net-dsa-rtl8365mb-isolate-ports-via-PVID-0-instead-of-port-.patch`
- `727-net-dsa-rtl8365mb-isolate-ports-in-SVL-via-VID-0.patch`
- Модификации в `target/linux/generic/files/drivers/net/phy/{rtl8366_smi.c,rtl8366_smi.h,rtl8367b.c}`.

### Выводы по DSA:
1. Патчи `725..727` решают специфику взаимодействия RTL8367RB-VC с аппаратной изоляцией через порт-матрицу/PVID и VID 0 в режиме SVL (Shared VLAN Learning). При корректной настройке `rtl8197f_eth` + DSA обеспечивается разделение портов `lan1..lan3` и `wan` даже при наличии CPU-тега.
2. В `rtl8197f_eth_dsa_untag()` отсутствует обработка ошибок клонированных `skb` (исправлено через `skb_ensure_writable()`).

## 3. Аудит NIC драйвера (`rtl8197f_eth.c`)

1. **`rtl8197f_eth_tx_offload()`:** обнаружены и исправлены ошибки проверки длины линейного заголовка `skb_headlen(skb)` для VLAN (`ETH_P_8021Q`), IPv4 (`iph->ihl >= 5`), IPv6, TCP (`sizeof(struct tcphdr)` против ошибочного `sizeof(struct udphdr)`), а также потенциальный знаковый/беззнаковый underflow при некорректном `skb_checksum_start_offset()` или `th->doff`. (Коммит [`b96e828b65`](../target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_eth.c)).
2. **Останов и рестарт интерфейса (`rtl8197f_eth_stop`, `reset_work`, `set_ringparam`):** добавлены `synchronize_irq(ndev->irq)` и флаг `eth->opened` для предотвращения двойного `napi_disable()` при сбое реинициализации.

## 4. Аудит аппаратного NAT-движка (`rtl8197f_nat.c`)

### Подтверждённые и исправленные дефекты:
1. **`nat_netif_get()`:** привязка записей `SW_TBL_NETIF` шла только по MAC, что смешивало изолированные L3-интерфейсы с одинаковым MAC в один аппаратный VLAN. Исправлено ключом `(ifindex, mac)` (коммит [`2bc5b4bacf`](../target/linux/realtek/files-6.18/drivers/net/ethernet/realtek/rtl8197f_nat.c)).
2. **`nat_rule_parse()`:** отсутствовало отклонение потоков с `FLOW_DISSECTOR_KEY_CVLAN` и `FLOW_DISSECTOR_KEY_PPPOE`. Исправлено.
3. **`nat_rule_mangle()`:** отсутствовала проверка `(act->mangle.offset & 3)` для операций модификации Ethernet-заголовка (`FLOW_ACT_MANGLE_HDR_TYPE_ETH`). Исправлено.

### Опровергнутые гипотезы:
- Предварительное подозрение на двойное удаление из `list_head` при вызове `flow_block_cb_remove()` и `list_del(&block_cb->driver_list)` оказалось **ложным**: ядро манипулирует `block_cb->list` через `list_move`, тогда как драйвер использует отдельное поле `block_cb->driver_list`.
- Проверка порядка байтов в `flow_offload_eth_src()` подтвердила корректность работы маски `0xffff` на little-endian MIPS (соответствует `~htonl(0xffff)` на LE).

### Остаточные архитектурные ограничения (`rtl8197f_nat.c`):
1. **Wildcard outbound NAPT и 4-way хеш-коллизии:** аппаратная специфика RTL8197F допускает обход `nftables` / `conntrack` из LAN при наличии активной offloaded-сессии (см. `06_SECURITY_AUDIT.md`, `14_REMEDIATION_PLAN.md`).
2. **Аппаратный ARP / межподсетевой роутинг (`ROUTE_PROCESS_ARP`):** если на двух локальных подсетях включён hardware flow offload, switch core маршрутизирует пакеты между ними в обход правил `firewall4`. **Рекомендация для production:** если используются изолированные гостевые/IoT VLAN, не добавлять их интерфейсы в один flowtable с аппаратным offload, либо отключать hardware offload в `firewall4`.
