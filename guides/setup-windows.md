# Пошаговый гайд для Windows 10/11 (Python 3.12 + `.venv`)

Этот путь собран по реальной боевой настройке на Windows 10/11 с включённым VPN (**Clash Verge**) и браузером **Google Chrome**.

---

## 1. Почему на Windows лучше Python 3.12 `.venv`, а не Docker

- **Не нужен Docker Desktop и WSL2:** не нужно лезть в BIOS за виртуализацией и отдавать 3–4 ГБ оперативной памяти под виртуальную машину.
- **Нет конфликта с VPN:** контейнеры Docker внутри WSL2 на Windows часто теряют интернет или идут мимо туннеля Clash Verge, из-за чего `flow.google.com` и `vids.google.com` из контейнера не открываются. Локальный Python сразу работает через ваш рабочий VPN.
- **Чистота на диске:** папка `.venv` лежит внутри каждого сервиса и при желании удаляется как обычная папка.

---

## 2. Что должно быть установлено заранее

1. **Windows 10 / 11 (x64)**
2. **Python 3.12** — именно 3.12, чтобы все пакеты (`curl-cffi`, `bcrypt`, `cryptography`, `patchright`) поставились без компилятора C++:
   ```powershell
   winget install Python.Python.3.12
   ```
3. **Git для Windows:**
   ```powershell
   winget install Git.Git
   ```
4. **Google Chrome** (или Edge) с открытым аккаунтом Google AI Pro / Ultra под включённым VPN.

> **Важно про PowerShell 5.1 на Windows:** никогда не используйте `&&` между командами — в старом PowerShell это вызывает ошибку синтаксиса. Пишите команды по одной строчке или через `;`.

---

## 3. Автоматическая установка и патчинг через скрипты набора

Если вы запускаете всё сами (или через агента) из папки `antigravity-video-kit`:

### Шаг 1. Проверка окружения
```powershell
python scripts/preflight.py
```
Убедитесь, что Python, Git, порты `8000` и `8687`, а также `flow.google.com` и `vids.google.com` в статусе `OK`.

### Шаг 2. Установка сервисов и генерация секретов
Выберите путь без пробелов и русских букв, например `C:\Users\%USERNAME%\hardcoding-video-stack` (наш скрипт по умолчанию ставит `~/hardcoding-video-stack`):

```powershell
python scripts/setup_services.py --kit-env .env
```

Что произойдёт само:
- скачаются `vids2api`, `flow2api` и `Flow2API-Token-Updater`;
- создадутся виртуальные окружения `.venv` и поставятся зависимости;
- **ДО первого запуска** сгенерируются случайные пароли админки и API-ключи, запишется `host = "127.0.0.1"` в `config/setting.toml` и `.env`;
- права на `.env` и `config/setting.toml` закроются утилитой **`icacls`** (`/inheritance:r /grant:r "$($env:USERNAME):(R,W)"`) — это Windows-аналог `chmod 600`;
- создадутся ярлыки **`start-vids2api.bat`** и **`start-flow2api.bat`**.

### Шаг 3. Исправление всех известных ошибок Windows + Chrome
```powershell
python scripts/apply_patches.py
```
Патчер сам исправит все 5 граблей:
1. `This function must be called during a user gesture` в расширении Vids2API;
2. `缺少 SID, HSID` / `502 Upstream editor bootstrap failed` (Chromium Issue #189 — добавление `http://google.com/*`);
3. `Unexpected Vids document initialization` (новый формат Google Vids `parts[].commands` + безопасный `try/except`);
4. `Unexpected Vids media URL` (`*.usercontent.google.com` и лимит MP4 200 МБ);
5. Права `http://*.google.com/*` и `127.0.0.1` в `Flow2API-Token-Updater`.

---

## 4. Запуск серверов

1. Откройте папку `hardcoding-video-stack` в Проводнике Windows.
2. Дважды кликните **`start-vids2api.bat`** — откроется консоль с надписью `Uvicorn running on http://127.0.0.1:8687`. **Окно не закрывайте** (можно свернуть).
3. Дважды кликните **`start-flow2api.bat`** — откроется второе окно: `Uvicorn running on http://127.0.0.1:8000`.
4. Проверьте из терминала (или попросите агента):
   ```powershell
   python scripts/check_health.py
   ```

---

## 5. Подключение аккаунта в Chrome

### Шаг А. `Vids2API` (без капчи!)
1. Откройте `http://127.0.0.1:8687/` → сверху справа переключите язык на **English**.
2. Войдите: логин `admin`, пароль скопируйте из `vids2api\.env` (`VIDS2API_ADMIN_PASSWORD=`). *(Если идёт Zoom-демонстрация — сначала поставьте экран на паузу!)*
3. Откройте **System config → Extension push** → включите тумблер **Enable push endpoint** → нажмите **Save** → скопируйте токен (`ext_...`).
4. В Chrome откройте `chrome://extensions`, включите **Режим разработчика** (справа вверху), нажмите **Загрузить распакованное расширение** и выберите папку **`hardcoding-video-stack\vids2api\extension`**.
5. Откройте `https://vids.google.com` и создайте новый пустой документ Vids.
6. Нажмите на чёрный значок **`V`** справа от адресной строки:
   - Сервер: `http://127.0.0.1:8687` *(без `/api/extension/push`)*
   - Токен: ваш `ext_...`
   - Нажмите синюю кнопку отправки.

### Шаг Б. `Flow2API`
> ⚠️ Не перепутайте! Папку `flow2api\extension` **НЕ берём** — это воркер капчи. Нам нужна отдельная папка **`hardcoding-video-stack\Flow2API-Token-Updater`**.

1. Откройте `http://127.0.0.1:8000/` → **English** → войдите (`admin` + `FLOW2API_ADMIN_PASSWORD` из `flow2api\.env`).
2. В разделе **System Config** скопируйте **Connection Token**.
3. В `chrome://extensions` нажмите **Загрузить распакованное расширение** и выберите **`hardcoding-video-stack\Flow2API-Token-Updater`**.
4. Откройте в соседней вкладке `https://flow.google.com/projects`.
5. Нажмите на значок расширения Flow2API Token Updater, вставьте адрес `http://127.0.0.1:8000/api/plugin/update-token`, `Connection Token` и ваш email Google → нажмите **Save & Test**.

### Проверка
```powershell
python scripts/check_health.py --quotas --mask-email
```
Вы должны увидеть оба аккаунта: в Vids статус `Ready` (например `500/500`), в Flow статус `active=True` и баланс кредитов.

---

## 6. Важная особенность VPN на Windows (`HTTP 400 Bad Request`)

Когда вы пишете свои скрипты на Windows при включённом Clash Verge, запросы к `http://127.0.0.1:...` через обычный `curl.exe` или стандартный `urllib` могут улетать в системный прокси (`127.0.0.1:7897`) и получать **`HTTP 400 Bad Request`**.

- В наших скриптах `check_health.py` и `video_cli.py` это уже исправлено (`ProxyHandler({})`).
- Если проверяете через `curl.exe` вручную — всегда добавляйте флаг:
  ```powershell
  curl.exe --noproxy 127.0.0.1,localhost http://127.0.0.1:8687/health
  ```
