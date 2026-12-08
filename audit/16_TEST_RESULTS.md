# 16. Результаты проверок и тестирования

## 1. Ограничения среды выполнения (блокеры полной сборки)

- Аудит и правки выполнялись на хосте **Windows**.
- Демон Docker Desktop Linux engine (`npipe:////./pipe/dockerDesktopLinuxEngine`) не был запущен/недоступен, а локальный кросс-компилятор (`mipsel-openwrt-linux-gcc`), утилиты `quilt`, `cppcheck`, `shellcheck`, `clang` в среде хоста отсутствуют.
- **Следствие:** полная сборка образа OpenWrt (`make -j$(nproc)`), компиляция ядра Linux 6.18.52 под `mipsel` и запуск на реальном роутере **не выполнялись на данном хосте** и честно отражены как неподтверждённые сборкой. Полная инструкция воспроизводимой сборки приведена в [`18_BUILD_GUIDE.md`](18_BUILD_GUIDE.md), а план проверки на устройстве — в [`17_HARDWARE_VALIDATION_PLAN.md`](17_HARDWARE_VALIDATION_PLAN.md).

## 2. Выполненные проверки и их фактические результаты

Все перечисленные ниже проверки выполнены скриптом верификации после финального коммита `f909b6092f`:

### 2.1. Структурная проверка unified diff всех патчей (`148` файлов)
- **Охват:** все `.patch` файлы в `package/kernel/mac80211/patches/rtl/`, `target/linux/realtek/patches-6.18/` и `package/kernel/mac80211/patches/subsys/393-*.patch` (всего **148** патчей).
- **Проверяемые инварианты:** точное совпадение счётчиков старых/новых строк (`old_cnt == old_len`, `new_cnt == new_len`) в каждом заголовке `@@ -a,b +c,d @@` и монотонная согласованность смещений `new_start - old_start` между блоками.
- **Результат:** `PATCH_CHECK: scanned=148 errors=0` (после первоначального выявления и исправления 4 несоответствий в коммите `f909b6092f`).

### 2.2. Проверка синтаксиса Python и юнит-тест `realtek-cvimg.py`
- `py_compile`: успешно пройдено для `OpenWRT-WR1500/scripts/realtek-cvimg.py` и `recovery_install.py`.
- Функциональный тест `realtek-cvimg.py`: сгенерирован синтетический образ невыровненного размера (`1026` байт) с `--signature cs6c --start-addr 0x80a00000 --burn-addr 0x80a00000`.
- **Результат:** `CVIMG_TEST: sig=b'cs6c' addr=0x80a00000 burn=0x80a00000 flen=1028 body_len=1028 cksum16=0x0000`.

### 2.3. Проверка синтаксиса shell-скриптов (`sh -n` через Git Bash POSIX sh)
Проверены:
- `package/utils/luci-app-cpuclk/root/etc/init.d/cpuclk` — `SH_SYNTAX OK`
- `target/linux/realtek/rtl8197f/base-files/etc/board.d/02_network` — `SH_SYNTAX OK`
- `target/linux/realtek/rtl8197f/base-files/etc/board.d/04_defaults` — `SH_SYNTAX OK`
- `target/linux/realtek/base-files/lib/upgrade/platform.sh` — `SH_SYNTAX OK`
- `tftp.sh` — `SH_SYNTAX OK`
- `release.sh` — `SH_SYNTAX OK`

### 2.4. Проверка бинарных релизных артефактов и цепочки поставки
- Контрольная сумма `C:\programming\WR1500\recovery.bin` проверена: размер `11,206,715` байт, SHA-256 `ab3c8edb617efdbcd36e1bd67ded4f802698b952939f1f08bda7053572db9b2c` полностью совпадает с официальным файлом `sha256sums` релиза `wr1500-2026.09.28-17.40-snapshot`.
- Проверены индексы `https://packages.tdrk.dev/wr1500-2026.09.28-17.40-snapshot/`, подпись ECDSA `custom/packages.adb` и содержимое `luci-theme-proton2025-1.4.2-r1.apk`.

## 3. Непроверенные на этом хосте аспекты (подлежат обязательной проверке на этапе сборки / железа)
- Сборка `target/linux/realtek` и пакета `kmod-mac80211` / `cudy-bdinfo-read` / `rt-loader` компилятором GCC под `mipsel_24kc`.
- Применение патчей `quilt` поверх реального распакованного дерева ядра 6.18.52 и backports mac80211.
- Стресс-тестирование трафика, DFS, NAPI stall, разгона и `sysupgrade` на физическом Cudy WR1500 V1.0.
