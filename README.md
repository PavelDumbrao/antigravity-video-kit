# antigravity-video-kit — бесплатная генерация видео и картинок из подписки Google AI / Antigravity (Windows, macOS и VPS)

Набор скриптов, пошаговых гайдов и готовый скилл для вашего ИИ-агента: подключает к агенту сразу два встроенных «бензобака» из вашей подписки **Google AI Pro / Ultra (Google Antigravity)**:

1. **[Vids2API](https://github.com/TheSmallHanCat/vids2api)** — мост к **Google Vids**:
   - видео в нативном **1080p** (и 720p) со звуком (`text`, `animate` из фото, `ingredients` до 7 фото, `edit` v2v, `extend`, `upscale`);
   - картинки и озвучка (`vids-speech`);
   - **работает без капчи**.
2. **[Flow2API](https://github.com/TheSmallHanCat/flow2api)** — мост к **Google Flow**:
   - фото **Nano Banana 3** (2K, 0 кредитов) и **Nano Banana 2.1**;
   - видео **Omni 1.2 Flash** (3–15 сек со звуком, `extend`) и **Veo 3.1** (до 1080p на Pro и 4K на Ultra).

> **Главная проблема «из коробки» уже решена в этом наборе.**
> Обычные репозитории `vids2api` и `flow2api` на свежем Chrome (Manifest V3), Windows с VPN (Clash Verge) и актуальном Google Vids/Flow выдают 7 разных ошибок подряд (`user gesture`, `缺少 SID, HSID`, `Unexpected Vids document initialization`, `Unexpected Vids media URL`, `HTTP 400` через локальный прокси, `Flow frontend image RPC returned no downloadable media` на `lh3`-ссылках с 15.12.2026 и падение капчи `502` / Google CSP `Trusted Types`).
> Скрипты этого набора **автоматически патчат все известные грабли** (включая PR #215 для картинок и авто-фолбек капчи `primary → yescaptcha` с 180-с cooldown), настраивают локальную безопасность (`127.0.0.1`, случайные пароли, `chmod 600` / `icacls`), 20-минутный автопуш сессии и ставят агенту готовый скилл.

---

## Быстрый старт (1 минута)

Откройте своего ИИ-агента (**Google Antigravity**, **Claude Code**, **Codex**, **Cursor**, **ZCode** или **OpenCode**) и вставьте этот текст:

```text
Склонируй репозиторий https://github.com/PavelDumbrao/antigravity-video-kit, прочитай AGENTS.md и проведи меня шаг за шагом до полной настройки Vids2API и Flow2API, установки скилла и первого тестового видео.
```

Агент сам определит вашу систему, задаст 3 коротких вопроса, проверит компьютер, поставит и пропатчит оба сервиса, а благодаря режиму `--auto-sync-all` сам настроит оба расширения без копирования паролей — вам останется сделать ровно 2 клика в `chrome://extensions` и принять первое тестовое видео.

### Почему 2 клика в Chrome всё-таки делает человек (и почему Chrome MCP не нужен)
На Windows Chrome 127+ защищает cookie системным шифрованием (App-Bound Encryption), на macOS ключ лежит в Keychain, а сам браузер Chrome запрещает автоматизировать `chrome://extensions`. Вместо сложной установки Node.js и Chrome MCP агент сам подготавливает токены в защищённых `local_defaults.json` — от вас нужно только выбрать две папки в `chrome://extensions` при открытых вкладках `vids.google.com` и `flow.google.com`.

---

## Квоты подписки Google AI (Pro vs Ultra 20x)

| Сервис | Google AI Pro (~$20/мес) | Google AI Ultra 20x ($200/мес) | Примечание |
|---|---|---|---|
| **Google Vids (`Vids2API`)** | **500 сек** видео/мес · 30 фото · ~∞ TTS | **10 000 сек** видео/мес (~2 ч 46 мин) · 1 000 фото · ~∞ TTS | Списывается **по секундам** (ролик 10 с = 10 сек квоты), без капчи |
| **Google Flow (`Flow2API`)** | **1 000 кредитов/мес** (+50/день) | **25 000 кредитов/мес** (+50/день) | Фото Nano Banana 3 = 0 кр., Omni 720p = 3 кр./сек, 4K — только Ultra |

*Бонус: при покупке зарубежной подписки Google AI / Antigravity внутри также доступны модели Gemini 4 (Neon / Carbon / Hydrogen), Claude Sonnet 5.5, NotebookLM и Colab GPU.*

---

## Три варианта установки (выберите свой)

| Вариант | Кому подходит | Как работает | Подробный гайд |
|---|---|---|---|
| **Windows 10/11 (Python 3.12 `.venv`)** | Ноутбук или ПК на Windows с VPN / Clash Verge | Локально без Docker Desktop и WSL2: не конфликтует с VPN, закрыто `icacls`, запуск по `.bat` | [guides/setup-windows.md](guides/setup-windows.md) |
| **macOS (Python 3.12 `.venv`)** | Быстрый старт прямо на MacBook под VPN / Clash Verge | Локально в `.venv`, `chmod 600`, ярлыки `.command`, авто-обновление токенов через расширение Chrome/Comet | [guides/setup-macos.md](guides/setup-macos.md) |
| **Зарубежный VPS (Docker + SSH-туннель)** | Боевая схема 24/7 без VPN на ноутбуке | Сервисы крутятся в Docker на VPS (`127.0.0.1`), с MacBook/Windows подключаетесь по SSH-туннелю | [guides/setup-vps-docker.md](guides/setup-vps-docker.md) |

Если у вас ещё нет зарубежного Google-аккаунта и рабочего прокси/VPN — начните с [guides/prereqs-account-and-proxy.md](guides/prereqs-account-and-proxy.md) и набора [`google-lt-proxy-kit`](https://github.com/PavelDumbrao/google-lt-proxy-kit).

---

## Структура репозитория

```text
antigravity-video-kit/
├── AGENTS.md                        # Пошаговый сценарий для ИИ-агента (точка входа)
├── CLAUDE.md / GEMINI.md            # Перенаправление агентов на AGENTS.md
├── .env.example                     # Шаблон локальных ключей и адресов
├── guides/
│   ├── prereqs-account-and-proxy.md # Аккаунт Google, прокси/VPN, тарифы Pro/Ultra
│   ├── setup-windows.md             # Полный гайд для Windows 10/11 (Python 3.12 .venv)
│   ├── setup-macos.md               # Полный гайд для macOS (локально + путь на VPS)
│   ├── setup-vps-docker.md          # Схема на зарубежном VPS с Docker и SSH-туннелем
│   ├── troubleshooting.md           # Все известные грабли и способы починки
│   └── security-checklist.md        # Безопасность на ноутбуке и на созвонах в Zoom
├── scripts/
│   ├── preflight.py                 # Проверка ОС, Python, Git, портов и доступа к Flow/Vids
│   ├── setup_services.py            # Клонирование, .venv, случайные ключи, 127.0.0.1, права, ярлыки
│   ├── apply_patches.py             # Автопатчи всех 7 известных ошибок Vids2API, Flow2API (lh3 + fallback) и автопуша
│   ├── check_health.py              # Проверка /health, статусов и квот без показа секретов
│   ├── parallel_upscale_4k.py       # Параллельная нарезка по 10 с + транзитный V2V → нативный 4K/1080p апскейл
│   └── video_cli.py                 # Единый CLI (фото, видео, --upsample, --video V2V, data: URI) без прокси-ошибок
└── skills/
    └── antigravity-video/
        ├── SKILL.md                 # Скилл для агента: как выбирать модель, экономить квоты и генерировать
        └── references/
            └── models-and-api.md    # Полный справочник режимов, лимитов и API-контрактов
```

---

## Безопасность (коротко)

- Сервисы привязываются **строго к `127.0.0.1`** — они недоступны извне и из вашей Wi-Fi сети.
- Никогда не отправляйте в чат агенту или посторонним содержимое `.env`, `setting.toml`, `ext_...`, `connection_token` и файлы cookie.
- Во время демонстрации экрана (Zoom / Meet) ставьте показ на паузу перед открытием панелей токенов.
- Неофициальные обёртки (`vids2api`, `flow2api`) используют сессию браузера — при желании экспериментируйте на отдельном/вторичном Google-аккаунте. Подробнее: [guides/security-checklist.md](guides/security-checklist.md).

## Лицензия
MIT.
