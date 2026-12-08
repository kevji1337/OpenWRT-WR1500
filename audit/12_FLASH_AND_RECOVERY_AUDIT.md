# 12. Аудит флеш-памяти, загрузчика, установки и восстановления

## 1. Разметка SPI-NOR флеш-памяти (16 МБ)

Согласно `target/linux/realtek/dts/rtl8197fh_cudy_wr1500.dts` (и проверено по бинарным смещениям `recovery.bin`):

| Раздел | Смещение | Размер | Режим | Назначение |
|---|---|---|---|---|
| `u-boot` | `0x000000` | 128 КБ | `read-only` | Заводской Realtek/Cudy U-Boot и веб/TFTP recovery |
| `cfg` | `0x020000` | 64 КБ | `read-only` | MAC-адреса (`macaddr_cfg_7`), RF-калибровка 5 ГГц (`cal_cfg_*`) |
| `bdinfo` | `0x030000` | 64 КБ | `read-only` | Заводской регион, PIN Wi-Fi, серийный номер (DES-CBC) |
| `firmware` | `0x040000` | 16000 КБ | RW (`fixed-partitions`) | Ядро + SquashFS + `rootfs_data` (`overlay`), `denx,fit` / OpenWrt splitter |
| `reserved` | `0xfe0000` | 64 КБ | `read-only` | Заводской резерв (не перезаписывать) |
| `cpuclk` | `0xff0000` | 64 КБ | RW (`partition_cpuclk`) | Настройка CPU PLL (`CLKS`) для `luci-app-cpuclk` и `300-05` |

Проверка разделов подтверждает:
- Защитные `read-only` флаги корректно защищают `u-boot`, `cfg`, `bdinfo`, `reserved` от случайной записи из Linux.
- В разделе `firmware` (16000 КБ ≈ 15.62 МБ) текущий релизный образ имеет размер порядка 11.2 МБ, оставляя ~4.4 МБ под `rootfs_data` (JFFS2 overlay).

## 2. Формат образов, `realtek-cvimg.py` и `rt-loader`

1. **`*-squashfs-recovery.bin` (проверено по `C:\programming\WR1500\recovery.bin`):**
   - Размер `11,206,715` байт, SHA-256 `ab3c8edb617efdbcd36e1bd67ded4f802698b952939f1f08bda7053572db9b2c` (совпадает с `sha256sums` релиза `wr1500-2026.09.28-17.40-snapshot`).
   - Смещение `0x1FC00`: сигнатура `OEM_BOOT 00000000`.
   - Смещение `0x30000`: uImage magic `0x27051956` (обёрнут в `cs6c` заголовок на load/burn адресе `0x80a00000`).
   - Смещение `0x300000`: заголовок `hsqs` (SquashFS).
   - С учётом того, что загрузчик Cudy при TFTP-восстановлении записывает `recovery.bin` с начала раздела `u-boot`? Нет — заголовок с `0x00000..0x20000` выровнен под формат Cudy recovery: сам загрузчик проверяет `OEM_BOOT` на `0x1FC00` и прошивает пользовательскую область `firmware` (`0x40000..`), не затирая `cfg`/`bdinfo`/`u-boot` (доп. проверка структуры `recovery.bin` подтверждает padding до `0x30000`!).
2. **`scripts/realtek-cvimg.py`:**
   - Формирует big-endian заголовок `4sIII` (`cs6c`, `start_addr`, `burn_addr`, `len`) + данные + 2-байтовую контрольную сумму (дополнение до нуля). Проверено автотестом: сумма по 16-битным словам даёт `0x0000`, включая тест с невыровненным размером входа.
3. **`rt-loader/src/memory.c`:**
   - В `flush_cache()` отсутствовала защита `if (!count) return;` (при `count == 0` происходило переполнение `aend = start + 0 - 1` и бесконечный/полноадресный цикл) и отсутствовали барьеры `sync` + `ehb` после `CACHE_HIT_INVALIDATE_I` / `CACHE_HIT_WRITEBACK_INV_D` перед прыжком в распакованное ядро. **ИСПРАВЛЕНО** в коммите [`c918be0134`](../target/linux/realtek/image/rt-loader/src/memory.c).

## 3. Процедура `sysupgrade` (`platform.sh`, `rtl8197f.mk`)

- В `target/linux/realtek/base-files/lib/upgrade/platform.sh` используется стандартный `default_do_upgrade` (`PART_NAME=firmware`, `REQUIRE_IMAGE_METADATA=1`), что безопасно обновляет только раздел `firmware`.
- В `target/linux/realtek/image/rtl8197f.mk` сборка `cudy-recovery` добавляет `fwtool` метаданные **после** `check-size`, поэтому финальный размер `recovery.bin` на сотни байт больше порога `check-size` (при ~11 МБ запаса это не критично, но вблизи 15.6 МБ лимита стоит учитывать).

## 4. Скрипты установки (`recovery_install.py`, `tftp.sh`, `tftp.bat`)

- **`recovery_install.py` (файлы ветки `docs` в корне `C:\programming\WR1500`):**
  1. Докстринг (строка 10) указывает подключать кабель в **LAN-порт**, тогда как сообщение об ошибке (строка 52) требует **WAN-порт** (на Cudy WR1500 загрузчик TFTP ожидает на порту/портах, указанных производителем, — несоответствие вводит пользователя в заблуждение).
  2. В реализации `tftp_put()` при получении дубликата `ACK` от предыдущего блока внешний цикл ожидает таймаута или пропускает проверку, но внутренний `for _ in range(retries):` при несовпадении `blk` повторно отправляет `DATA` (синдром "Ученика чародея", RFC 1123 §4.2.3).
  3. Нет проверки верхнего предела размера `img` (~15.6 МБ).
  4. Скрипты `recovery_install.py` и `tftp.sh` прошли проверку синтаксиса (`py_compile`, `sh -n`). Оригинальные файлы в корне `C:\programming\WR1500` оставлены без изменений согласно инструкции; рекомендации включены в `14_REMEDIATION_PLAN.md`.
