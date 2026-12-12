---
name: antigravity-video
description: Генерация фото, видео 720p/1080p/4K и речи через локальные Vids2API (Google Vids) и Flow2API (Google Flow) на подписке Google AI Pro / Ultra (Antigravity). Используй, когда пользователь просит сгенерировать картинку или видео через свой аккаунт Google / Antigravity / Vids2API / Flow2API, оживить фото, продлить сцену, сделать TTS или проверить остаток квот.
---

# `antigravity-video` — генерация видео, фото и речи через Vids2API и Flow2API

Этот навык позволяет агенту генерировать медиа напрямую через локальные мосты к вашей подписке **Google AI Pro / Ultra**:
- **`Vids2API`** (`http://127.0.0.1:8687`) — Google Vids: видео **1080p** со звуком, `animate` из фото, `ingredients` (до 7 фото), `edit` (v2v), `extend`, `upscale`, картинки и речь. **Без капчи.**
- **`Flow2API`** (`http://127.0.0.1:8000`) — Google Flow: фото **Nano Banana 3** (2K, 0 кредитов!), видео **Omni 1.2 Flash** (3–15 с со звуком, `extend`), **Veo 3.1**.

Полный каталог моделей и API-схем — в [`references/models-and-api.md`](references/models-and-api.md).

---

## Матрица выбора: что использовать

| Задача | Рекомендуемый сервис | Почему |
|---|---|---|
| Видео **1080p** без возни с капчей | **`Vids2API`** (`--mode text --size 1920x1080`) | В Vids нет reCAPTCHA, нативное 1080p |
| Оживить 1 фото + речь (`animate`) | **`Vids2API`** (`--mode animate --image photo.jpg`) | Отличное удержание персонажа по фото |
| Картинка по тексту (Nano Banana 3, **0 кр.**) | **`Flow2API`** (`gemini-nano-banana-3-landscape-2k`) | На Flow фото не тратят кредиты |
| Параллельная генерация пачки (3–10 сцен сразу) | **`Flow2API`** (`omni-1.2-flash-*`) | Flow поддерживает параллельность, а Vids — строго 1 поток на аккаунт |
| Нужен быстрый TTS WAV на английском/разных голосах | **`Vids2API`** (`vids-speech`, голос `Fenrir` / `Puck`) | Практически бесконечная квота (~999 999) |

---

## Быстрые команды (через `scripts/video_cli.py`)

Всегда вызывай `scripts/video_cli.py` из корня `antigravity-video-kit` (или передавай `--env путь/к/.env`). Скрипт сам отключает системный прокси VPN для `127.0.0.1`, ставит `Idempotency-Key` и правильно кодирует base64.

1. **Проверить оба сервиса:**
   ```bash
   python3 scripts/video_cli.py status
   ```

2. **Фото в `Vids2API` (без капчи):**
   ```bash
   python3 scripts/video_cli.py vids-image --prompt "..." --out out/pic.jpg
   ```

3. **Видео в `Vids2API` (3–15 сек, 720p или 1080p):**
   ```bash
   python3 scripts/video_cli.py vids-video --mode text --seconds 5 --size 1920x1080 --prompt "..." --out out/clip.mp4
   ```
   *(Печатает `SOURCE_ID <id>` — сохраняй его, если нужно сразу сделать `extend`, `edit` или `upscale`.)*

4. **Оживить фото в `Vids2API` (`animate`):**
   ```bash
   python3 scripts/video_cli.py vids-video --mode animate --image face.jpg --seconds 8 --size 1080x1920 --prompt "..." --out out/anim.mp4
   ```

5. **Фото в `Flow2API` (Nano Banana 3, 0 кредитов):**
   ```bash
   python3 scripts/video_cli.py flow-image --model gemini-nano-banana-3-landscape-2k --prompt "..." --out out/nb3.jpg
   ```

6. **Видео в `Flow2API` (Omni 1.2 Flash со звуком) и продление (`--extend`):**
   ```bash
   python3 scripts/video_cli.py flow-video --model omni-1.2-flash-6s-portrait --prompt "..." --out out/f1.mp4
   # Если нужно продлить сразу по MEDIA_ID:
   python3 scripts/video_cli.py flow-video --model omni-1.2-flash-extend-6s-portrait --extend "<MEDIA_ID>" --prompt "..." --out out/f2.mp4
   ```

---

## Правила экономии квот и качества

1. **Пробы делай короткими (`3–4` сек), а не по 15 сек.** Оба сервиса списывают квоту за каждую принятую генерацию (Vids — строго по секундам, Flow — ~3 кр./с). Перед длинным запуском согласуй расход с пользователем.
2. **Проверь лимит до серии:** `python3 scripts/check_health.py --quotas --mask-email`.
3. **В `Vids2API` 1 аккаунт = 1 генерация за раз.** Не запускай два параллельных `vids-video` на одном аккаунте — второй получит `HTTP 429 busy`.
4. **В `Vids2API` `extend` / `edit` / `upscale` делай СРАЗУ по `SOURCE_ID`**, пока активен тот же документ и не запускалась другая генерация.
5. **В `Flow2API` на длинных цепочках `extend`:**
   - потолок одной цепочки `omni-1.2-flash-extend` — около **40 секунд**;
   - в промежуточных 10-с блоках **не пиши** `pause, mouth closed` в конце блока — иначе на стыке возникает стоп-кадр или скачок деталей.
6. **Не выводи в чат ключи из `.env`, пароли админки и cookie.**

---

## Грабли / Уроки

- Запросы с локальной машины к `127.0.0.1` через стандартный `urllib` или `curl.exe` на Windows с Clash Verge падают с `HTTP 400 Bad Request` → всегда использовать `ProxyHandler({})` в Python и `--noproxy 127.0.0.1,localhost` в `curl.exe` (в `video_cli.py` и `check_health.py` встроено). _(Antigravity · Gemini 4 Neon (High) · 12.12.2026)_
- Передача `data:image/png;base64,...` в `Vids2API` даёт `400 invalid_image`, а в `Flow2API` наоборот требуется `data:` URI → использовать `video_cli.py`, который разделяет форматы автоматически. _(Antigravity · Gemini 4 Neon (High) · 12.12.2026)_
- Ссылки на медиа из `Flow2API` короткоживущие и приходят с кавычками или в `<video src='...'>` без расширения → скачивать сразу и очищать кавычки. _(Antigravity · Gemini 4 Neon (High) · 12.12.2026)_
- В `Vids2API` `upscale` / `extend` / `edit` через `source_id` работают только до следующей генерации на том же аккаунте, а передача внешнего MP4 в `edit` может зависать на `acceptance_unknown` → цепочки `base -> extend -> upscale` выполнять подряд, без перерыва на другие задачи. _(Antigravity · Gemini 4 Neon (High) · 12.12.2026)_

---

## Авторство и история правок

| Дата | Харнесс · модель | Что сделано |
|---|---|---|
| 12.12.2026 | Antigravity · Gemini 4 Neon (High) | Создан начальный кроссплатформенный скилл `antigravity-video` для `antigravity-video-kit` (Windows, macOS, VPS) на базе опыта Павла и Александры |
