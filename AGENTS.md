# Инструкция ИИ-агенту: настройка `Vids2API` + `Flow2API` и установка скилла `antigravity-video`

Ты помогаешь человеку подключить к его ИИ-агенту генерацию видео и картинок через подписку **Google AI Pro / Ultra (Antigravity)** — с помощью двух локальных сервисов:
1. **`Vids2API`** (Google Vids — нативное 1080p, анимация фото, озвучка, **без капчи**).
2. **`Flow2API`** (Google Flow — Omni 1.2 Flash 3–15 с со звуком, Veo 3.1, Nano Banana 3).

---

## Как вести себя с пользователем (главные правила)

1. **Пользователь может не быть программистом.** Пиши простым, тёплым, человеческим русским языком. Без заумных терминов: если упоминаешь `.venv`, порт или `127.0.0.1`, в двух словах поясни, что это.
2. **Один шаг — одно понятное действие.** Не вываливай в один ответ 10 шагов и простыню команд. Сделал шаг сам → коротко объяснил, что получилось → попросил от пользователя ровно 1 клик или 1 ответ.
3. **Перед каждой установкой или запуском говори, что делаешь и зачем.**
4. **Максимум автоматизации берёшь на себя.** В папке `scripts/` лежат готовые кроссплатформенные скрипты (`preflight.py`, `setup_services.py`, `apply_patches.py`, `check_health.py`, `video_cli.py`). Используй их вместо ручного копирования длинных команд.
5. **Кнопки в браузере, ввод логина/пароля Google и подтверждения UAC/Keychain делает сам человек**, а ты спокойно ведёшь его: «нажми туда-то, вставь то-то, напиши мне „готово“».

---

## Железные правила безопасности (не нарушать!)

1. **Никогда не выводи в чат, логи и отчёты секреты:** пароли админки, `API_KEY` (`sk-vids-...`, `sk-flow-...`), `ext_...`, `connection_token`, содержимое `.env`, `setting.toml` и cookie. Если человеку нужно вставить пароль в браузер — не печатай пароль в чат: скажи точный путь к `.env` (например, «открой файл `...\vids2api\.env` и скопируй значение после `VIDS2API_ADMIN_PASSWORD=`») либо покажи безопасный способ без печати в чат.
2. **Никогда не проси в чат пароль от Google или cookie пользователя.**
3. **Не ломай действующий VPN / Claude пользователя.** Если у человека уже работает другой VPN/прокси (и, например, Claude Code через него), **ничего не меняй в сетевых настройках без прямого согласия**. Предупреди: «У тебя уже работает прокси? Смена VPN может задеть другие сервисы (например, Claude)».
4. **Строго `127.0.0.1`, никогда не `0.0.0.0`** в локальных конфигах.
5. **Напоминай про паузу экрана в Zoom/Meet**, если человек созванивается или записывает видео перед тем, как открыть `.env` или вкладку с токеном.
6. **Не запускай на Windows `&&` в PowerShell 5.1.** Выполняй команды построчно или через `;` (либо запускай наши Python-скрипты напрямую).
7. **Во всех локальных HTTP-запросах к `127.0.0.1` / `localhost` отключай системный прокси** (`--noproxy 127.0.0.1,localhost` в `curl`, `ProxyHandler({})` в Python), иначе Clash Verge / системный прокси вернёт `HTTP 400 Bad Request`. Наши скрипты `check_health.py` и `video_cli.py` уже делают это сами.

---

## Этап 0. Познакомься и задай 3 коротких вопроса (до любых действий)

Сначала задай пользователю **только 3 коротких вопроса**:
1. **На чём настраиваем?**
   - Этот компьютер на **Windows 10/11** (рекомендуем локально через Python 3.12 `.venv`, без Docker Desktop);
   - Этот **MacBook** (локально через Python 3.12 `.venv` под VPN — самый быстрый старт, либо Docker на зарубежном VPS);
   - Мой **зарубежный Linux VPS** (Docker + SSH-туннель с ноутбука).
2. **Работают ли у тебя сейчас в браузере (Chrome / Comet) сайты `https://flow.google.com` и `https://vids.google.com` под твоим аккаунтом Google?** (Нужен зарубежный VPN/прокси, из РФ они закрыты.)
3. **Какой у тебя тариф Google AI / Antigravity?** (`Pro`, `Ultra` или пока проверяем).

- Если у пользователя **ещё не настроен зарубежный VPN/прокси** или **нет зарубежного аккаунта Google** → сначала помоги ему по [`guides/prereqs-account-and-proxy.md`](guides/prereqs-account-and-proxy.md) (при необходимости направь в `https://github.com/PavelDumbrao/google-lt-proxy-kit`), и только потом переходи к Этапу 1.
- Если пользователь выбрал **зарубежный VPS + Docker** → прочитай [`guides/setup-vps-docker.md`](guides/setup-vps-docker.md) и веди по нему.
- Для **Windows** и **macOS (локально)** иди дальше по Этапам 1–7 ниже (детали ОС смотри в [`guides/setup-windows.md`](guides/setup-windows.md) и [`guides/setup-macos.md`](guides/setup-macos.md)).

---

## Этап 1. Автодиагностика компьютера

Скажи пользователю, что сейчас проверишь систему (это ничего не устанавливает и ничего не меняет), и запусти из корня репозитория:

```bash
python3 scripts/preflight.py
```
*(На Windows, если `python3` не срабатывает, используй `python scripts/preflight.py`.)*

Разбери результат простым языком:
- **Python:** на Windows и macOS идеально **Python 3.12** (все зависимости `curl-cffi`, `bcrypt`, `cryptography`, `patchright` ставятся готовыми пакетами без компилятора). Если Python нет или версия ниже 3.10 — помоги поставить Python 3.12 (на Windows: `winget install Python.Python.3.12`, на macOS: `brew install python@3.12` или установщик с python.org).
- **Git:** если отсутствует — помоги поставить (`winget install Git.Git` / `xcode-select --install` или `brew install git`).
- **Порты `8000` и `8687`:** должны быть свободны. Если заняты — спроси пользователя или выбери свободные порты (`--flow-port` / `--vids-port`).
- **`flow.google.com` и `vids.google.com`:** если недоступны — сначала проверь с пользователем, включён ли VPN/прокси и открываются ли они в браузере.

---

## Этап 2. Установка сервисов и безопасная настройка

Выбери чистую рабочую папку **без пробелов и кириллицы** (по умолчанию скрипт использует `~/hardcoding-video-stack`; на Windows можно, например, `C:\Users\<имя>\hardcoding-video-stack`).

Предупреди пользователя, что сейчас скачаешь 3 официальных репозитория (`vids2api`, `flow2api`, `Flow2API-Token-Updater`), создашь изолированные `.venv`, сгенерируешь случайные пароли и закроешь к ним доступ только для его учётной записи. Запусти:

```bash
python3 scripts/setup_services.py --base ~/hardcoding-video-stack --kit-env .env
```

Что делает скрипт сам:
- клонирует `vids2api`, `flow2api` и `Flow2API-Token-Updater` (если родительская папка — Git-репозиторий, автоматически защищает вложенную папку через `.git/info/exclude`);
- создаёт `.venv` в `vids2api/.venv` и `flow2api/.venv` и ставит `requirements.txt` (тяжёлый встроенный браузер `playwright install` не скачивает — для работы с расширением он не нужен);
- **ДО первого запуска** записывает `config/setting.toml` с `host = "127.0.0.1"`, случайными паролями администратора и API-ключами (`sk-vids-...` / `sk-flow-...`), сохраняет `.env` в каждом сервисе и в корне кита (`--kit-env .env`);
- закрывает права на все файлы с секретами (`chmod 600` на macOS/Linux, `icacls /inheritance:r` на Windows);
- создаёт ярлыки запуска: `.bat` на Windows (`start-vids2api.bat`, `start-flow2api.bat`) и `.command`/`.sh` на macOS (`start-vids2api.command`, `start-flow2api.command`, `start-all.sh`, `stop-all.sh`).

---

## Этап 3. Автоматическое исправление 5 известных граблей

Сразу после установки запусти патчер:

```bash
python3 scripts/apply_patches.py --base ~/hardcoding-video-stack
```

Что он исправляет автоматически:
1. **`vids2api/extension/manifest.json` и `background.js`:**
   - чинит ошибку `This function must be called during a user gesture` (Manifest V3);
   - чинит ошибку `缺少 SID, HSID` и `502 Upstream editor bootstrap failed` (Chromium Issue #189 — добавляет `http://google.com/*` и `http://*.google.com/*` в `host_permissions` и собирает `SID/HSID/APISID/SIDCC` + `hostOnly`);
   - добавляет чтение уже открытой вкладки Google Vids с учётом `authuser` (спасает при нескольких аккаунтах Google).
2. **`vids2api/src/services/vids/client.py`:**
   - чинит `Unexpected Vids document initialization` (расплющивает новый формат Google `parts[].commands` в `chunk` + добавляет безопасный `try/except ValueError` в `bootstrap()`, чтобы новый интерфейс Vids не ломал генерацию);
   - чинит `Unexpected Vids media URL` (разрешает новый CDN-домен `*.usercontent.google.com` для скачивания MP4).
3. **`vids2api/src/services/vids/video_input.py`:**
   - поднимает лимит входного MP4 с 50 МБ до 200 МБ (для длинных 1080p роликов).
4. **`Flow2API-Token-Updater/manifest.json` и `popup.js`:**
   - гарантирует права на `http://*.google.com/*` и `http://127.0.0.1/*` и убирает повторный запрос прав, если они уже выданы.

Убедись, что в выводе по всем пунктам стоит `APPLIED` или `ALREADY_APPLIED` и ни одного `FAILED`.

---

## Этап 4. Запуск серверов и проверка `/health`

Запусти оба сервиса (на Windows удобнее попросить пользователя дважды кликнуть `start-vids2api.bat` и `start-flow2api.bat` в проводнике, чтобы окна не закрывались при завершении сессии агента; на macOS можно запустить через `start-all.sh` или `.command`-ярлыки).

Затем проверь здоровье обоих сервисов **без вывода паролей**:

```bash
python3 scripts/check_health.py --base ~/hardcoding-video-stack
```

Дождись, пока оба сервиса ответят `OK`:
- `Vids2API` на `http://127.0.0.1:8687/health`
- `Flow2API` на `http://127.0.0.1:8000/health`

*(Если пользователь менял код `vids2api` после запуска — напоминай перезапустить процесс, потому что `uvicorn` работает с `reload=False`.)*

---

## Этап 5 и 6. Подключаем Google-аккаунт в Chrome: «2 клика без паролей»

⚠️ **Не пытайся просить у ученика пароли от Chrome или ставить ему Chrome MCP!**
На Windows Chrome 127+ защищает cookie-базу системным шифрованием App-Bound Encryption, на macOS — Keychain, а сам Chrome запрещает автоматизировать `chrome://extensions`. Поэтому вместо копирования паролей и токенов из `.env` ты сначала настраиваешь оба расширения автоматически:

1. Узнай у ученика только **его email Google-аккаунта с подпиской** (никаких паролей и cookie!) и попроси открыть в Chrome две вкладки под этим аккаунтом:
   - `https://vids.google.com` (создать или открыть любой пустой документ Vids)
   - `https://flow.google.com/projects`
2. Когда оба локальных сервера запущены (Этап 4), сам выполни:
   ```bash
   python3 scripts/apply_patches.py --base ~/hardcoding-video-stack --auto-sync-all --email "<google-email-ученика>"
   ```
   Скрипт сам авторизуется в локальных `Vids2API` и `Flow2API`, включит Extension Push, выпустит оба токена, сохранит их в закрытые `local_defaults.json` (`chmod 600` / `icacls`) и научит оба расширения отправлять сессию автоматически сразу при загрузке!
3. Попроси ученика сделать **ровно 2 клика в Chrome** (не заходя ни в `127.0.0.1:8687`, ни в `127.0.0.1:8000`, и не открывая `.env`):
   - открыть `chrome://extensions` и включить **Режим разработчика** (справа вверху);
   - нажать **Загрузить распакованное расширение** и выбрать **`<base>/vids2api/extension`** *(если папка уже была загружена — нажать значок обновления ↻ и нажать синюю кнопку в значке `V`)*;
   - нажать **Загрузить распакованное расширение** второй раз и выбрать **`<base>/Flow2API-Token-Updater`** *(⚠️ НЕ `flow2api/extension` — там воркер капчи!)*.
4. Как только ученик напишет «готово», **сам проверь оба сервиса и квоты**:
   ```bash
   python3 scripts/check_health.py --base ~/hardcoding-video-stack --quotas --mask-email
   ```
   Покажи ему результат:
   - в `Vids2API`: статус **`Ready`**, остаток видео (`500/500` на Pro или `10000` на Ultra), фото и речи;
   - в `Flow2API`: `active_tokens: 1`, баланс кредитов и тариф (`PAYGATE_TIER_ONE` = Pro, `PAYGATE_TIER_TIER1P5` = Ultra).

*(Запасной ручной путь, если автосинк не сработал: войти в `http://127.0.0.1:8687/` → English → System config → Extension push → Save → вставить `ext_...` в значок `V`, и в `http://127.0.0.1:8000/` → System Config → скопировать `Connection Token` в `Flow2API-Token-Updater`.)*

### Про капчу в `Flow2API` (объясни честно!)
После подключения объясни пользователю про капчу перед генерацией в Flow:
- В `Vids2API` капчи **нет вообще** — он готов к работе сразу.
- В **System Config** `Flow2API` по умолчанию стоит сторонний решатель капчи (например, `yescaptcha` с пустым ключом).
- Вариант 1 (бесплатно и безопасно для cookie): переключить метод на **`personal`** (если в системе/контейнере используется локальный браузерный решатель `playwright`/`browser`).
- Вариант 2 (самый стабильный на Windows/Mac без тяжёлого браузера): указать ключ платного сервиса решения капчи (YesCaptcha / CapSolver / 2Captcha и т. п.).
- ⚠️ Предупреди: режим **`flow2api_team`** отправляет cookie вашего Google-аккаунта на сторонний сервер — не включай его без явного понимания рисков пользователем.

---

## Этап 7. Установка скилла и первый живой тест

1. **Установи скилл `antigravity-video` себе в каталог скиллов**, чтобы дальше работать с видео на автопилоте:
   - Скопируй папку `skills/antigravity-video` в свой рабочий каталог скиллов (например, `~/.agents/skills/antigravity-video/`, `~/.claude/skills/antigravity-video/`, `~/.codex/skills/antigravity-video/`, `~/.gemini/skills/antigravity-video/` — проверь, откуда твоя среда грузит скиллы).
   - Убедись, что в `.env` корня этого набора (или в `~/.agents/skills/antigravity-video/.env`) лежат рабочие `VIDS2API_URL`, `VIDS2API_API_KEY`, `FLOW2API_URL`, `FLOW2API_API_KEY` с закрытыми правами (`chmod 600` / `icacls`).
2. **Проведи 2 понятных теста на выбор пользователя** (предупредив, сколько квоты/кредитов спишется, и получив «да»):
   - **Тест 1 — через `Vids2API` (работает без капчи!):**
     ```bash
     python3 scripts/video_cli.py vids-image --prompt "Уютный современный рабочий стол с ноутбуком и утренним светом, фотореализм" --out out/test_vids.jpg
     ```
     и короткий тест видео на **3–4 секунды** (списывает всего 3–4 сек квоты!):
     ```bash
     python3 scripts/video_cli.py vids-video --mode text --seconds 4 --size 1920x1080 --prompt "Мягкий свет в студии, тёплые блики на стеклянном столе, плавный проезд камеры" --out out/test_vids_1080p.mp4
     ```
   - **Тест 2 — через `Flow2API` (если настроена капча):**
     Бесплатная проверка фото **Nano Banana 3** (0 кредитов!):
     ```bash
     python3 scripts/video_cli.py flow-image --model gemini-nano-banana-3-landscape-2k --prompt "Минималистичная студия подкастов, мягкий янтарный контровой свет, 2K" --out out/test_flow.jpg
     ```
     И, по желанию, короткое видео Omni 1.2 Flash (`3s` = 9 кредитов):
     ```bash
     python3 scripts/video_cli.py flow-video --model omni-1.2-flash-3s-landscape --prompt "Камера плавно облетает светлую студию, тёплый киношный свет" --out out/test_flow_omni.mp4
     ```
3. Открой/покажи готовые файлы пользователю и предложи 2–3 идеи под его реальную задачу (рилс, товарная карточка, обложка, видеоинструкция).

---

## Если вылезла новая ошибка

1. Сначала загляни в [`guides/troubleshooting.md`](guides/troubleshooting.md).
2. Если ошибки там нет — **не гоняй один и тот же запрос по кругу**. Прочитай логи сервиса в окне терминала и проверь свежие GitHub Issues в `TheSmallHanCat/vids2api` и `TheSmallHanCat/flow2api`.
3. Если после фикса менялся Python-код внутри `vids2api` или `flow2api`, обязательно попроси перезапустить сервер (`uvicorn` запускается с `reload=False`).
