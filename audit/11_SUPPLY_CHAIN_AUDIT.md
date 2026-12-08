# 11. Аудит цепочки поставки (Supply Chain Security) и зависимостей

## 1. Состав зависимостей и источников сборки (SBOM-обзор)

| Компонент / Фид | Источник / Версия | Подтверждение | Риски / Замечания |
|---|---|---|---|
| **OpenWrt Base** | `r36593` (`220866c5cf`, 2026-09-23) + 79 локальных коммитов | `version.buildinfo`, `git log` | Snapshot-ветка (не стабильный релиз OpenWrt 24.10/25.x) |
| **Linux Kernel** | `6.18.52`, `vermagic: 20664910df72dc5f8e0669ed0a1ae39c` | `profiles.json`, `.manifest` | Актуальная ветка ядра 6.18; локальные патчи в `target/linux/realtek/` |
| **C library / Toolchain** | `musl` (`libc 1.2.6-r5`), `libgcc1 14.4.0-r5`, `binutils` | `.manifest` | — |
| **Feed `packages`** | `https://git.openwrt.org/feed/packages.git^7f0f2d43acc004846be7208579dec79b4c109ee8` | `feeds.buildinfo` | Зафиксирован по SHA в buildinfo, но `feeds.conf.default` не пиннит commit SHA |
| **Feed `luci`** | `https://git.openwrt.org/project/luci.git^0834d099439e4ba788b4c33c54616d8ee9df5c6e` | `feeds.buildinfo` | То же |
| **Feed `routing`, `telephony`, `video`** | `cc66db23...`, `2618106d...`, `094bf58d...` | `feeds.buildinfo` | Включены как `m` в `config.buildinfo`, но не опубликованы на `packages.tdrk.dev` (404) |
| **Feed `custom`** | `src-link custom /home/tdrk/openwrt/stock/custom-feed` | `feeds.buildinfo`, `custom/packages.adb` | **CRITICAL REPRODUCIBILITY GAP**: содержит `luci-theme-proton2025` (`1.4.2-r1`), отсутствует в публичном Git-репозитории |
| **Wi-Fi Firmware blobs** | `rtw8197g_fw.bin` (60 368 B, SHA-256 `247480a7df3d26ce7f96a1fbbb13b340db02d966a8956592241dce61c739aef2`), `rtw8832br_fw.bin` (951 288 B, SHA-256 `ef6224994a4fd75160c3ad5180d4d34e308404d274130444ca87f8e44ebae35a`) | `package/firmware/*/files/` | Проприетарные бинарные blob'ы из стоковой прошивки; в Makefile нет `PKG_SOURCE_URL` / `PKG_HASH` |
| **Ключевые пакеты userspace** | `apk-mbedtls 3.0.5-r4`, `busybox 1.38.0-r3`, `dnsmasq 2.93-r3`, `dropbear 2026.94-r2`, `firewall4 2025.03.17~b6e51575-r2`, `libmbedtls21 3.6.7-r1`, `libopenssl3 3.5.8-r3`, `nftables-json 1.1.6-r4`, `smartdns 46.1-r1`, `pbr 1.2.2-r20`, `wireguard-tools 1.0.20260223-r2`, `wpad-basic-mbedtls 2026.08.07~831364bf-r3`, `collectd 5.12.0-r56`, `tcpdump-mini 4.99.7-r1`, `iperf3 3.20-r1` | `.manifest` | — |

## 2. Аудит инфраструктуры распространения и `packages.tdrk.dev`

1. **Транспорт и подпись пакетов APK v3:**
   - Репозиторий `https://packages.tdrk.dev/%v` (`wr1500-2026.09.28-17.40-snapshot`) работает по HTTPS (`nginx/1.30.6`).
   - Проверка `custom/packages.adb` подтвердила наличие встроенной DER ECDSA-подписи (`0x30 0x46 0x02 0x21 ...`) в соответствии с механизмом `apk mkndx --sign $(BUILD_KEY_APK_SEC)` (`package/Makefile:199`).
   - Публикация привязана к версии прошивки (`wr1500-2026.09.28-17.40-snapshot`), kernel `vermagic` совпадает (`20664910df72dc5f8e0669ed0a1ae39c`).
2. **Выявленные риски цепочки поставки:**
   - **[HIGH] Отсутствие исходного кода `custom-feed` (`luci-theme-proton2025`) в Git:** В `config.buildinfo` включён `CONFIG_PACKAGE_luci-theme-proton2025=y`, а `feeds.buildinfo` ссылается на локальный каталог `/home/tdrk/openwrt/stock/custom-feed`. Сборка с оригинальным `config.buildinfo` из чистого клона невозможна без удаления `luci-theme-proton2025` или внешнего получения исходников темы; кроме того, код установленной по умолчанию темы не поддаётся аудиту из репозитория.
   - **[MEDIUM] Несовпадение `feeds.conf.default` и `feeds.buildinfo`:** `feeds.conf.default` не фиксирует коммиты фидов (указывает на HEAD веток), а `feeds.buildinfo` фиксирует их только в релизе. Для воспроизводимой сборки необходимо использовать `feeds.buildinfo` / точные SHA.
   - **[MEDIUM] Несоответствие `config.buildinfo` и `packages.tdrk.dev` / `README.md`:** В `config.buildinfo` включены `CONFIG_FEED_routing=m`, `telephony=m`, `video=m` и `CONFIG_ALL_KMODS=y`, но на `packages.tdrk.dev` фиды `routing`/`telephony`/`video` возвращают `404` на `index.json` (README честно предупреждает об этом, но неиспользуемые ссылки остаются в `/etc/apk/repositories`? — требуется проверка с включённым `CONFIG_FEED_*=m`, где `FeedSourcesAppendAPK` комментирует `m`-фиды `# %U/...`).
   - **[MEDIUM] Единая точка доверия (Single-maintainer build host):** Образы релизов и ключи подписи APK генерируются на машине разработчика (`release.sh` использует `rsync` по SSH с `tdrk@teslogic:openwrt`), без воспроизводимой CI/CD-сборки на GitHub Actions (воркфлоу в `.github/workflows/` унаследованы от upstream OpenWrt и не собирают релизы `cudy_wr1500`).
   - **[INFO] Отсутствие отсоединённых подписей (GPG/minisign) на `sha256sums` GitHub-релиза:** В релизе есть `sha256sums`, проверка целостности при скачивании опирается только на HTTPS к GitHub.
   - **[INFO] Не-перенастраиваемый `feeds.conf`:** `release.sh` проверяет `sha256sums` перед загрузкой (хорошая практика), но `config.buildinfo` не содержит хешируемых исходников для `rtw8197g_fw.bin` и `rtw8832br_fw.bin`.

## 3. Проверка применимости известных CVE (предварительная)

- База OpenWrt `r36593` (сентябрь 2026 по датам коммитов дерева) использует свежие версии `mbedtls 3.6.7`, `openssl 3.5.8`, `dnsmasq 2.93`, `dropbear 2026.94`, `busybox 1.38.0`, `linux 6.18.52`.
- Однако отключение `CONFIG_KERNEL_STACKPROTECTOR` в `config.buildinfo` увеличивает эксплуатабельность любых переполнений стека в ядре/драйверах, а отсутствие `CONFIG_KERNEL_KALLSYMS` затрудняет расследование сбоев в `ramoops`.
- Подтверждено отсутствие `luci-theme-proton2025` в исходниках для локального аудита (исключение: можно скачать `.apk` и разобрать содержимое, чтобы убедиться в отсутствии скрытых скриптов).
