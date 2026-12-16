# Решение проблем и все известные грабли

Справочник реальных ошибок, собранных на живых запусках в Windows 10/11, macOS и Docker на VPS.

---

## Грабли №1. `This function must be called during a user gesture` (расширение Vids2API)
- **Симптом:** при нажатии кнопки в расширении `Vids2API Pool Pusher` появляется красная ошибка `This function must be called during a user gesture`.
- **Причина:** в Chrome Manifest V3 фоновый service worker не может вызывать `chrome.permissions.request()` вне прямого клика.
- **Решение:** запустите `python3 scripts/apply_patches.py` (добавляет `http://127.0.0.1/*` и `http://localhost/*` в `manifest.json` и проверку `chrome.permissions.contains()` в `background.js`), затем в `chrome://extensions` нажмите **Обновить (↻)** на карточке расширения.

---

## Грабли №2. `缺少 SID, HSID` и `502 Upstream editor bootstrap failed`
- **Симптом:** вы точно залогинены в Google Vids в браузере, но расширение пишет `当前浏览器未登录 Google（缺少 SID, HSID）` либо сервер возвращает `502 Upstream editor bootstrap failed`.
- **Причина (Chromium Issue #189):** cookie `SID`, `HSID`, `APISID`, `SIDCC` не имеют флага `Secure`, поэтому Chromium не отдаёт их расширению без разрешения на `http://google.com/*` и `http://*.google.com/*` в `manifest.json`.
- **Решение:** `apply_patches.py` добавляет нужные `http://`-разрешения, читает cookie по двум источникам (`docs.google.com` и `google.com`) и сохраняет `hostOnly`. После патча нажмите **Обновить (↻)** на карточке расширения.

---

## Грабли №3. `Unexpected Vids document initialization` или `Multiple Vids document chunks are not supported`
- **Симптом:** cookie доходят до `Vids2API`, но импорт аккаунта падает на `bootstrap()`.
- **Причины две:**
  1. Google обновил внутренний формат bootstrap-документа (`parts[].commands` вместо `chunk`).
  2. Вы открыли сложный документ с несколькими сценами вместо нового пустого документа Vids.
- **Решение:**
  1. Запустите `apply_patches.py` (вставляет `parts -> chunk` и безопасный `try ... except ValueError` в `vids2api/src/services/vids/client.py`).
  2. **Обязательно перезапустите процесс `Vids2API`** (`uvicorn` работает с `reload=False`, поэтому правки кода не подхватываются на лету!).
  3. Для подключения аккаунта откройте **новый пустой документ** на `https://vids.google.com` (`vids.new`).

---

## Грабли №4. Путаница с двумя расширениями `Flow2API`
- **Симптом:** загрузили папку `flow2api/extension`, но там странный «Captcha Worker» вместо окна подключения аккаунта.
- **Причина:** `flow2api/extension` — это воркер для решения капчи, а не импортер токенов.
- **Решение:** используйте отдельный репозиторий **`Flow2API-Token-Updater`** (наш `setup_services.py` скачивает его в `<base>/Flow2API-Token-Updater`, а `apply_patches.py` добавляет туда все нужные права).

---

## Грабли №5. `HTTP 400 Bad Request` на локальных запросах (`127.0.0.1`)
- **Симптом:** сервер запущен, в браузере открывается, а локальный Python-скрипт или `curl.exe` на Windows получает `HTTP 400 Bad Request`.
- **Причина:** системный HTTP-прокси VPN (например, Clash Verge на `127.0.0.1:7897`) перехватывает запрос к `127.0.0.1` и отправляет его через прокси.
- **Решение:**
  - используйте наш `scripts/video_cli.py` и `scripts/check_health.py` — в них уже стоит `ProxyHandler({})`;
  - для `curl.exe` всегда добавляйте `--noproxy 127.0.0.1,localhost`.

---

## Грабли №6. `Unexpected Vids media URL` или `A valid MP4 up to 50 MiB`
- **Симптом:** в Google Vids видео сгенерировалось (и квота списалась), но `Vids2API` не может его скачать или принять для `edit`/`extend`.
- **Причина:** Google отгружает готовые MP4 с домена `*.usercontent.google.com`, которого не было в белом списке апстрима, а 1080p-клипы после продления весят больше 50 МБ.
- **Решение:** `apply_patches.py` уже добавляет `.usercontent.google.com` в оба белых списка `client.py` и поднимает `MAX_VIDEO_BYTES` до `200 MiB` в `video_input.py`. После патча перезапустите `Vids2API`.

---

## Грабли №7. `Flow frontend image RPC returned no downloadable media` (картинки в Flow2API с 15.12.2026)
- **Симптом:** на фото (`Nano Banana 3` / `2.1`) запрос к Google идёт ~15 с, возвращает `200`, а затем падает с `Flow frontend image RPC returned no downloadable media` (и через 3 ошибки подряд авто-отключает токен).
- **Причина:** с 15.12.2026 `ogiZ0b` возвращает signed-ссылки `https://lh3.googleusercontent.com/asb/...` без сегмента `/image/`, требующие cookie-сессию при скачивании `=s0`.
- **Решение:** запустите свежий `python3 scripts/apply_patches.py` (включает патч PR #215, который скачивает оригинал и передаёт `data:` URI; а `video_cli.py` умеет декодировать `data:` URI автоматически). Если токен успел отключиться — включите его в панели `Flow2API`.

---

## Грабли №8. Сбой капчи в Flow2API (`502` на `flow2api_team` / CSP `Trusted Types` в `personal`)
- **Симптом:** `captcha.haqimi.uk` отдаёт `HTTP 502`, встроенный `personal` виснет из-за нового CSP Google (`require-trusted-types-for 'script'`), а `browser` падает по таймауту.
- **Решение:** `apply_patches.py` встраивает автоматический фолбек капчи с 180-секундным cooldown. В **System Config** укажите ключ **YesCaptcha** (`RecaptchaV3TaskProxylessM1S9`, ~35 pts за решение) — даже если основным выбран бесплатный режим, при сбое запрос сразу перейдёт на YesCaptcha без пауз.

---

## Частые ошибки уже в процессе генерации

| Ошибка | Что значит | Как чинить |
|---|---|---|
| `没有可用的Token` (`503` в Flow2API) | Протухла cookie-сессия Flow (Google часто ротирует `1PSIDTS/3PSIDTS`) | Откройте `flow.google.com/projects`, нажмите кнопку пуша в `Flow2API-Token-Updater` (`apply_patches.py` ставит автопуш каждые `20` мин!) и убедитесь, что токен включён |
| `HTTP 429 busy` в Vids2API | В одном аккаунте Vids уже идёт генерация | Vids работает строго в 1 поток на 1 аккаунт. Дождитесь окончания или пустите задачу параллельно в `Flow2API` |
| `invalid_image` (`400` в Vids2API) | В `image_base64` попал префикс `data:image/png;base64,` | Vids2API принимает **чистый base64 без префикса** (в отличие от Flow2API). Используйте `video_cli.py` — он сам кодирует правильно |
| `400 INVALID_ARGUMENT / REQUEST_REFUSED` при `edit`/`extend` в Vids2API | Внешний `video_base64` загружен, но Google Vids отклоняет его на генерации (квота не тратится) | В `Vids2API` `edit`/`extend`/`upscale` работают только по `source_id` свежего клипа Vids. Для V2V внешнего MP4 используйте `Flow2API` (PR #214 `jIps6`) |
| `idempotency_required` (`400` в Vids2API) | Не передан заголовок `Idempotency-Key` | Всегда передавайте уникальный `Idempotency-Key` (`video_cli.py` генерирует UUID автоматически) |
| `source_id` не найден при `upscale`/`extend` в Vids2API | Между базовой генерацией и апскейлом прошла другая генерация | В Vids2API `upscale` / `extend` / `edit` нужно вызывать **сразу** после генерации исходного клипа по его `SOURCE_ID` |
| Дальние чанки длинного MP4 пустые без видео | В контейнере аудио длиннее видеопотока (`format.duration` 60 с, а `streams[0]` видео — 15 с) | Всегда проверяйте `ffprobe` раздельно по потокам (`scripts/parallel_upscale_4k.py` делает это автоматически) |
| Несколько Google-аккаунтов в одном окне Chrome (`/u/1/`) | Расширение берёт куки или `authuser=0` от другого аккаунта | Создайте **отдельный профиль Chrome** специально под аккаунт с подпиской Google AI |
| Новая ошибка от Google | Вёрстка/API Google снова изменились | Попросите агента посмотреть логи сервера и проверить свежие Issues в `TheSmallHanCat/vids2api` и `TheSmallHanCat/flow2api` |
