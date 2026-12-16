# Справочник моделей, квот и API-контрактов (`Vids2API` + `Flow2API`)

## 1. `Vids2API` (Google Vids, порт по умолчанию `8687`)

### Квоты и сброс
- **Google AI Pro:** `500` секунд видео/мес, `30` фото/мес, `~999 999` TTS.
- **Google AI Ultra 20x:** `10 000` секунд видео/мес, `1 000` фото/мес, `~999 999` TTS.
- **Важно:** квота считается **по секундам** (ролик 12 с = 12 сек квоты) и является общей с веб-интерфейсом `vids.google.com`. Сброс — 1-го числа месяца (не ровно в 00:00 МСК).
- **Параллельность:** строго `1` генерация за раз на `1` аккаунт (второй одновременный запрос получает `HTTP 429 busy`).

### Эндпоинты и обязательные правила
- **Заголовки:** `Authorization: Bearer <VIDS2API_API_KEY>` и **обязательный** `Idempotency-Key: <UUID>` на всех `POST`-запросах генерации.
- **Base64:** строго **чистый base64 без префикса** `data:image/...;base64,`.
- **Видео (`POST /v1/videos`):**
  - `model`: `"vids-video"`
  - `mode`: `"text" | "animate" | "ingredients" | "edit" | "extend" | "upscale"`
  - `seconds`: `3..15` (для `upscale` — длина исходника `3..10`)
  - `size`: `"1280x720" | "720x1280" | "1920x1080" | "1080x1920"`
  - `shot_mode`: `"auto" | "long_take" | "montage"`
  - `image_base64` (для `animate`), `images_base64` (для `ingredients` до 7 фото), `source_id` (для `extend` / `edit` / `upscale`).
- **Картинки (`POST /v1/images/generations`):** `model: "vids-image"`.
- **Речь (`POST /v1/audio/speech`):** `model: "vids-speech"`, `voice` (`Puck`, `Fenrir`, `Kore`, `Charon`, `Aoede`, `Leda`, `Orus`, `Zephyr` и др.), выход WAV 24 кГц моно, до 4096 символов.

---

## 2. `Flow2API` (Google Flow, порт по умолчанию `8000`)

### Квоты и стоимость
- **Тарифы:** Free `50`/день; Pro `+1 000`/мес; Ultra `$100` `+10 000`/мес; Ultra 20x `$200` `+25 000`/мес (+50/день).
- **Фото (`Nano Banana 3` / `2.1`):** `0` кредитов.
- **Omni 1.2 Flash:** `3` кр./сек (720p, 1–10 с), `6` кр./сек (11–15 с сверх 10 с), `extend` = `3` кр./сек.
- **Veo 3.1 Lite:** `5` кр. (Ultra) / `10` кр. (Pro), на Ultra 20x в режиме Lower Priority UI = `0` кр.
- **Апскейл в Flow:** `1080p` = `0` кр. (1–10 с) / `+1` кр./с свыше 10 с (требует минимум Pro); `4K` = `50` кр. + `5` кр./с (только Ultra).

### Основные имена моделей (`/v1/chat/completions`, `stream: true`)
- **Фото:**
  - `gemini-nano-banana-3-landscape-2k` / `-portrait-2k` / `-square-2k` / `-4k`
  - `gemini-3.1-flash-image-landscape` / `-portrait`
- **Видео:**
  - `omni-1.2-flash-{3..15}s-{landscape,portrait}` (11–15 с требуют подписки)
  - `omni-1.2-flash-extend-{3..10}s-{landscape,portrait}` (передаётся `extend://<MEDIA_ID>`)
  - `omni-1.2-flash-upscale-{1080p,4k}-{landscape,portrait}` (передаётся `upsample://<MEDIA_ID>`, только для одиночных клипов `<=15 с`)
  - `veo-3.1-{lite,fast,quality}-{4,6,8}s-{landscape,portrait}`
  - `veo-3.1-{lite,fast,quality}-i2v-{4,6}s-{landscape,portrait}`
  - `veo-3.1-{lite,fast}-r2v-8s-{landscape,portrait}` (до 3 реф-картинок)

### Капча в `Flow2API`
- В отличие от `Vids2API`, Google Flow требует решения reCAPTCHA Enterprise:
  - `personal` / `browser`: локальный браузер (бесплатно, cookie никуда не уходят — удобно в Docker на VPS, но может блокироваться новым CSP Google `require-trusted-types-for 'script'`).
  - `yescaptcha` / `capsolver` / `twocaptcha` / `captcharun`: платный API-ключ в **System Config** (для `yescaptcha` рекомендуется `RecaptchaV3TaskProxylessM1S9`, ~35 pts ≈ ¥0.035 за токен; обязательно синхронизируется `solution.userAgent`).
  - `flow2api_team`: встроенный внешний сервис, **отправляет cookie аккаунта на сторонний сервер** — использовать с осторожностью (с 16.12.2026 возможен `502`).
  - **Авто-фолбек (`apply_patches.py`):** при `HTTP >= 500` или отказе основного режима `FlowClient` автоматически переключается на настроенный платный API-солвер (`yescaptcha` приоритетом) и ставит 180-секундный cooldown на `flow2api_team`.
