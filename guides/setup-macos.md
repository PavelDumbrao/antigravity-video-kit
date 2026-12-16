# Пошаговый гайд для macOS (MacBook: локально и с выносом на VPS)

На MacBook у вас есть два способа развёртывания:
- **Путь А (быстрый старт на самом MacBook, рекомендуем для начала):** через Python 3.12 `.venv` под включённым VPN/Clash Verge — без Docker Desktop, работает точно так же, как на Windows.
- **Путь Б (боевой, как у Павла 24/7):** сервисы живут в Docker на зарубежном VPS (Франция/Европа), а MacBook подключается к ним по защищённому SSH-туннелю и вообще не зависит от VPN на ноутбуке → см. [setup-vps-docker.md](setup-vps-docker.md).

Ниже — подробный разбор **Пути А (локально на MacBook)**.

---

## 1. Почему локально лучше `.venv` + расширение Chrome

На macOS с 8–16 ГБ памяти Docker Desktop съедает несколько гигабайт RAM и иногда конфликтует с TUN-интерфейсами VPN (Clash Verge / ClashX / Shadowrocket). Прямой запуск через `.venv` занимает копейки памяти и работает напрямую через системный VPN/прокси MacBook.

Кроме того, использовать расширение `Flow2API-Token-Updater` в Chrome/Comet надёжнее разового импорта cookie скриптом из Keychain: оно автоматически обновляет сессию Google каждый час, пока открыт браузер, и не упирается в блокировки доступа к базе cookie из авто-режима агентов.

---

## 2. Что должно быть установлено заранее

1. **Python 3.12** и **Git** (проверьте через `python3 --version` и `git --version`):
   ```bash
   brew install python@3.12 git
   ```
   *(Если `brew` не установлен — подойдёт официальный установщик Python 3.12 с python.org и `xcode-select --install` для Git.)*
2. **Google Chrome** или **Comet**, где в отдельном профиле уже выполнен вход в Google-аккаунт с подпиской Pro/Ultra, и под VPN открываются `https://flow.google.com` и `https://vids.google.com`.

---

## 3. Установка и патчинг (3 команды)

В папке `antigravity-video-kit`:

### Шаг 1. Диагностика
```bash
python3 scripts/preflight.py
```

### Шаг 2. Установка сервисов, `.venv` и закрытие прав (`chmod 600`)
```bash
python3 scripts/setup_services.py --base ~/hardcoding-video-stack --kit-env .env
```
Скрипт создаст `~/hardcoding-video-stack`, поставит зависимости, сгенерирует случайные пароли, привяжет оба сервиса строго к `127.0.0.1`, закроет `.env` и `config/setting.toml` правами `chmod 600` и создаст:
- двойной клик для Finder: `start-vids2api.command` и `start-flow2api.command`;
- фоновый запуск из терминала: `start-all.sh` и `stop-all.sh`.

### Шаг 3. Автопатчинг Chrome + Vids2API + Flow2API-Token-Updater
```bash
python3 scripts/apply_patches.py --base ~/hardcoding-video-stack
```

---

## 4. Запуск и проверка `/health`

Запустите оба сервиса в фоне:
```bash
bash ~/hardcoding-video-stack/start-all.sh
```
*(Либо просто дважды кликните `start-vids2api.command` и `start-flow2api.command` в Finder.)*

Проверьте здоровье:
```bash
python3 scripts/check_health.py --base ~/hardcoding-video-stack
```

---

## 5. Подключение расширений в Chrome / Comet (режим «2 клика без паролей»)

1. Откройте в Chrome / Comet под вашим аккаунтом Google AI:
   - `https://vids.google.com` (создайте новый пустой документ Vids);
   - `https://flow.google.com/projects`.
2. При запущенных серверах выполните (или пусть сделает агент):
   ```bash
   python3 scripts/apply_patches.py --base ~/hardcoding-video-stack --auto-sync-all --email "<ваш_email@gmail.com>"
   ```
   Скрипт сам настроит оба токена в закрытых `local_defaults.json` (`chmod 600`) — вам не нужно открывать `127.0.0.1` и копировать пароли из `.env`.
3. В `chrome://extensions` включите **Режим разработчика** и 2 раза нажмите **Загрузить распакованное расширение**:
   - выберите `~/hardcoding-video-stack/vids2api/extension`;
   - выберите `~/hardcoding-video-stack/Flow2API-Token-Updater` *(⚠️ НЕ `flow2api/extension`!)*.

*(Запасной ручной путь: в `http://127.0.0.1:8687/` скопировать `ext_...` в значок `V`, а в `http://127.0.0.1:8000/` — `Connection Token` в `Flow2API-Token-Updater`.)*

Проверьте подключение и квоты:
```bash
python3 scripts/check_health.py --base ~/hardcoding-video-stack --quotas --mask-email
```

---

## 6. Остановка и перезапуск на macOS

Если вы запускали через `start-all.sh`:
```bash
bash ~/hardcoding-video-stack/stop-all.sh
bash ~/hardcoding-video-stack/start-all.sh
```
Логи лежат в `~/hardcoding-video-stack/logs/vids2api.log` и `flow2api.log`.

---

## 7. Постоянный SSH-туннель через `LaunchAgent` (если сервисы на VPS)

Если вы выбрали **Путь Б** (серверы крутятся в Docker на зарубежном VPS) и используете расширение `Flow2API-Token-Updater` в Chrome/Comet с интервалом `20` минут, удобно держать SSH-туннель `127.0.0.1:8000` (и `8687`) постоянно поднятым через системный `LaunchAgent`.

Создайте файл `~/Library/LaunchAgents/com.local.video-stack-tunnel.plist` (подставьте свой SSH-алиас вместо `<YOUR_VPS_ALIAS>` и логи в `~/Library/Logs/`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.local.video-stack-tunnel</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/ssh</string>
        <string>-N</string>
        <string>-o</string><string>BatchMode=yes</string>
        <string>-o</string><string>ExitOnForwardFailure=yes</string>
        <string>-o</string><string>ServerAliveInterval=30</string>
        <string>-o</string><string>ServerAliveCountMax=3</string>
        <string>-L</string><string>127.0.0.1:8000:127.0.0.1:8030</string>
        <string>-L</string><string>127.0.0.1:8687:127.0.0.1:8031</string>
        <string><YOUR_VPS_ALIAS></string>
    </array>
    <key>KeepAlive</key><true/>
    <key>RunAtLoad</key><true/>
    <key>ThrottleInterval</key><integer>10</integer>
    <key>StandardOutPath</key><string>/tmp/video-stack-tunnel.out.log</string>
    <key>StandardErrorPath</key><string>/tmp/video-stack-tunnel.err.log</string>
</dict>
</plist>
```

Запуск одной командой:
```bash
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.local.video-stack-tunnel.plist
```
