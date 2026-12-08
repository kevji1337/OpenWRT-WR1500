# 18. Руководство по воспроизводимой сборке (Build Guide)

> **Статус на текущем хосте (Windows):** сборка на данном компьютере не выполнялась из-за отсутствия запущенного Linux-демона Docker Desktop (`dockerDesktopLinuxEngine`) и отсутствия локального Linux cross-toolchain (`mipsel-openwrt-linux-gcc`). Ниже приведена точная последовательность команд для сборки пропатченной прошивки в официальном CI-контейнере проекта (`.devcontainer/ci-env/devcontainer.json`) или на Linux (Ubuntu/Debian).

## 1. Требования к среде сборки

- ОС Linux x86_64 (или Docker-контейнер `ghcr.io/openwrt/buildbot/buildworker-v3.8.0:v9`, указанный в `.devcontainer/ci-env/devcontainer.json`).
- Пакеты OpenWrt build prerequisites (`build-essential`, `clang`, `flex`, `bison`, `g++`, `gawk`, `gcc-multilib`, `g++-multilib`, `gettext`, `git`, `libncurses-dev`, `libssl-dev`, `python3`, `python3-setuptools`, `rsync`, `swig`, `unzip`, `zlib1g-dev`, `file`, `wget`).
- Не менее 30 ГБ свободного места на диске.

## 2. Подготовка исходного кода и фидов

```bash
cd /path/to/OpenWRT-WR1500
git checkout audit/firmware-hardening

# Проверка чистоты рабочей копии (audit/ содержит только документацию)
git status -s

# Обновление стандартных фидов согласно feeds.conf.default
# Примечание: в оригинальной сборке использовался локальный custom-feed для luci-theme-proton2025,
# которого нет в git. Если он не нужен, его достаточно закомментировать или убрать из feeds.buildinfo.
./scripts/feeds update -a
./scripts/feeds install -a
```

## 3. Выбор конфигурации для Cudy WR1500 V1.0

Вариант А — минимальный профиль Cudy WR1500 из `config.buildinfo` релиза (предпочтительно с усилением ядра):
```bash
# Базовый выбор цели и профиля:
cat <<'EOF' > .config
CONFIG_TARGET_realtek=y
CONFIG_TARGET_realtek_rtl8197f=y
CONFIG_TARGET_realtek_rtl8197f_DEVICE_cudy_wr1500=y
# Рекомендуемое усиление ядра (см. WR-11 в 13_FINDINGS.md):
CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y
CONFIG_KERNEL_KALLSYMS=y
EOF

make defconfig
```

Вариант Б — воспроизведение точного набора пакетов официального снимка:
- Скопировать `release_artifacts/config.buildinfo` в `.config`, при необходимости удалить упоминания `luci-theme-proton2025` (если нет локального `custom-feed`), добавить:
  - `CONFIG_KERNEL_CC_STACKPROTECTOR_STRONG=y` (заменив `CONFIG_KERNEL_CC_STACKPROTECTOR_NONE=y`)
  - `CONFIG_KERNEL_KALLSYMS=y`
- Выполнить `make defconfig`.

## 4. Сборка и проверка

```bash
# 1. Проверка применения всех патчей ядра (включая 300-05) и mac80211 (100..131, 393):
make target/linux/prepare V=s
make package/kernel/mac80211/prepare V=s

# 2. Загрузка исходников и полная сборка:
make -j$(nproc) download
make -j$(nproc) V=w

# 3. Целевые артефакты для Cudy WR1500 появятся в:
ls -lh bin/targets/realtek/rtl8197f/*cudy_wr1500*
```

Ожидаемые файлы выхода:
- `openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-sysupgrade.bin` (обновление из работающего OpenWrt)
- `openwrt-realtek-rtl8197f-cudy_wr1500-squashfs-recovery.bin` (восстановление через TFTP / OEM bootloader, содержит `OEM_BOOT` по смещению `0x1FC00`)

## 5. Быстрый запуск через Docker (Linux / Windows при работающем Docker Desktop)

```bash
docker run --rm -it \
  -v "$(pwd)":/workdir \
  -w /workdir \
  ghcr.io/openwrt/buildbot/buildworker-v3.8.0:v9 \
  bash
```
Внутри контейнера выполнить шаги разделов 2–4 под пользователем `buildbot`.
