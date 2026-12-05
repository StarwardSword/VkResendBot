# VkResendBot

Асинхронный бот-мост на Python для двусторонней пересылки сообщений между групповыми чатами **ВКонтакте** и **Telegram** по настраиваемым маршрутам (`routes`).

## Возможности

- **Гибкая маршрутизация (`routes`)** — поддержка направлений `VK → Telegram`, `Telegram → VK`, а также нескольких маршрутов одновременно (включая `1 → N` и `N → 1`) с защитой от зацикливания.
- **Текстовые сообщения** — с указанием имени отправителя, HTML-экранированием (для Telegram) и автоматической разбивкой длинных текстов (> 4096 символов).
- **Ответы (`reply`) и пересланные сообщения (`fwd` / `forward_origin`)**:
  - Ответы пересылаются с цитатой исходного сообщения и автором.
  - Пересланные сообщения из Telegram (`forward_origin`) помечаются источником (пользователь, чат или канал со ссылкой).
  - Пересланные сообщения в VK (`fwd_messages`) разбираются рекурсивно (включая вложенные фото, видео и посты).
- **Фотографии** — выбор максимального разрешения, объединение альбомов (в Telegram через `send_media_group` и буферизацию `media_group_id`, в VK — батчи до 10 вложений).
- **Видео**:
  - `VK → Telegram`: скачивание видеофайла (до 50 МБ — лимит Telegram Bot API) через прямую ссылку или `yt-dlp`; при ошибке или превышении лимита — фоллбэк на превью + название + ссылку в VK.
  - `Telegram → VK`: видео ≤ 20 МБ (лимит `getFile` Telegram Bot API) загружается в VK документом (`DocMessagesUploader`, т.к. `video.save` недоступен для токенов сообществ); для видео > 20 МБ отправляется превью (если есть) и текстовое уведомление.
- **Посты со стены и репосты (`wall` + `copy_history`)** — пересылка текста, ссылки на оригинал, автора/сообщества и прикреплённых медиа.
- **Фильтрация лишнего** — стикеры, голосовые сообщения, аудио, опросы и системные сообщения игнорируются.
- **Устойчивость** — автоматическая обработка `TelegramRetryAfter` (FloodWait), rate-limit VK (код `6`) и кратковременных сетевых сбоев.

---

## Как работает бот

Бот построен по модульной асинхронной архитектуре (`asyncio`), разделённой на три независимых слоя:

```text
VKSource (vkbottle) ────────┐                       ┌──▶ TelegramTarget (aiogram v3)
                            ├──▶ Bridge (routes) ───┤
TelegramSource (aiogram) ───┘                       └──▶ VKTarget (vkbottle)
```

- Для каждой используемой платформы запускается **ровно один** цикл опроса (`VKSource` и/или `TelegramSource`) и **один** клиент бота.
- `Bridge` принимает пару `(Endpoint(type, chat_id), UnifiedMessage)` и направляет сообщение по всем маршрутам из `config.yaml`, чей `source` совпадает с источником.

### Структура проекта

```text
VkResendBot/
├── src/
│   ├── config.py                     # Загрузка и валидация .env + config.yaml (routes)
│   ├── logging_setup.py              # Настройка loguru
│   ├── main.py                       # Точка входа (asyncio event loop, shared clients)
│   ├── core/
│   │   ├── models.py                 # Endpoint, UnifiedMessage, ReplyContext, ForwardedMessage
│   │   ├── interfaces.py             # Абстрактные BaseSource и BaseTarget
│   │   ├── text_utils.py             # Общие утилиты разбивки и обрезки текста
│   │   └── bridge.py                 # Маршрутизатор сообщений по таблице routes
│   └── adapters/
│       ├── vk/
│       │   ├── source.py             # VKSource (vkbottle Bot Long Poll)
│       │   ├── target.py             # VKTarget (PhotoMessageUploader / DocMessagesUploader)
│       │   ├── parser.py             # Парсинг текста, медиа, постов, reply и fwd_messages
│       │   ├── formatter.py          # Текстовое форматирование для VK
│       │   └── video_downloader.py   # Скачивание видео VK (direct MP4 / yt-dlp)
│       └── telegram/
│           ├── source.py             # TelegramSource (aiogram v3 + буфер альбомов)
│           ├── target.py             # TelegramTarget (aiogram v3 + ретраи)
│           ├── parser.py             # Парсинг текста, медиа, reply и forward_origin
│           └── formatter.py          # HTML-форматирование для Telegram
├── tests/                            # Юнит-тесты (pytest)
├── config.yaml.example               # Шаблон YAML-конфигурации маршрутов
├── .env.example                      # Шаблон секретов
└── Dockerfile                        # Образ для запуска в Docker
```

---

## Подготовка ботов и получение ID чатов

### 1. Настройка бота сообщества ВКонтакте

1. Создай сообщество VK (или используй существующее) и перейди в **Управление → Работа с API**:
   - **Ключи доступа → Создать ключ:** отметь права **Управление сообществом**, **Сообщения сообщества**, **Фотографии сообщества** *(для отправки фото из Telegram в VK)* и **Документы сообщества** *(для отправки видео из Telegram в VK)*. Скопируй токен — это `VK_TOKEN`.
   - **Long Poll API:** включи API, выбери актуальную версию (`5.199`+) и на вкладке **Типы событий** отметь **Входящее сообщение (`message_new`)**.
2. В разделе **Сообщения → Настройки для бота** включи **Возможности ботов** и **Разрешить добавлять сообщество в беседы**.
3. Добавь бота в нужную беседу VK и выдай ему **доступ ко всей переписке** (или права администратора беседы).
4. **Как узнать `chat_id` (`peer_id`) беседы VK:**
   - Обычно для первой беседы бота это `2000000001`.
   - Чтобы узнать точно: выставь `LOG_LEVEL=DEBUG` в `.env`, запусти бота и напиши любое сообщение в беседу VK — в логе появится нужный `peer_id`.

### 2. Настройка Telegram-бота

1. Создай бота через [@BotFather](https://t.me/BotFather) и получи токен — это `TELEGRAM_TOKEN`.
2. **Обязательно для направления `Telegram → VK`:** отключи режим приватности в `@BotFather`:
   - Отправь `/setprivacy` → выбери своего бота → выбери **Disable**.
   - Если бот уже был добавлен в группу до отключения Privacy Mode — удали и добавь его заново (или выдай права администратора группы), иначе Telegram не будет присылать боту обычные сообщения участников.
3. Добавь бота в целевой групповой чат Telegram.
4. **Как узнать `chat_id` чата Telegram:**
   - Выставь `LOG_LEVEL=DEBUG` в `.env`, запусти бота и напиши сообщение в чат Telegram — в логе появится `chat_id` (для групп и супергрупп это отрицательное число, например `-1001234567890`).

---

## Установка и запуск (локально)

### Требования
- **Python 3.11+**
- *(Опционально)* `ffmpeg` в `PATH` — нужен `yt-dlp` для склейки отдельных видеопотоков VK.

### Шаги установки

1. Создай виртуальное окружение и установи зависимости:

   **Windows (PowerShell):**
   ```powershell
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   **Linux / macOS:**
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

2. Создай файлы конфигурации из шаблонов:
   - Скопируй `.env.example` → `.env` и впиши `VK_TOKEN` и `TELEGRAM_TOKEN`.
   - Скопируй `config.yaml.example` → `config.yaml` и настрой маршруты:
     ```yaml
     routes:
       - name: "vk-to-tg"
         source:
           type: vk
           chat_id: 2000000001
         target:
           type: telegram
           chat_id: -1001234567890

       - name: "tg-to-vk"
         source:
           type: telegram
           chat_id: -1001234567890
         target:
           type: vk
           chat_id: 2000000001
     ```

3. Запусти бота:

   **Windows (PowerShell):**
   ```powershell
   .venv\Scripts\python.exe -m src.main
   ```

   **Linux / macOS:**
   ```bash
   .venv/bin/python -m src.main
   ```

Остановка бота — `Ctrl+C` (выполняется корректное закрытие соединений VK и Telegram).

---

## Настройка cookies для `yt-dlp` (приватные видео VK)

Публичные видео из VK скачиваются без авторизации. Однако видео, **загруженные напрямую в приватную беседу**, VK помечает как приватные (`Access restricted` / `Video only available to signed-in users`) — чтобы `yt-dlp` мог их скачивать, нужны cookies аккаунта VK, состоящего в этой беседе.

Если cookies не настроены (или сессия истекла), бот не падает, а автоматически отправляет превью + прямую ссылку на видео в VK.

### Вариант 1 — Автоматическое чтение из браузера (по умолчанию)

По умолчанию бот автоматически берёт cookies из локального **Firefox** (`YTDLP_COOKIES_FROM_BROWSER=firefox`) — экспортировать вручную ничего не нужно.

1. Авторизуйся в VK (`vk.ru` / `vk.com`) в **Firefox** под аккаунтом, который состоит в нужной беседе *(на Windows Firefox работает стабильнее всего, т.к. Chrome/Edge 127+ используют App-Bound Encryption)*.
2. Запусти бота — cookies подтянутся автоматически (включая зеркалирование `.vk.ru` → `.vk.com`).
3. При желании в `.env` можно указать другой браузер (`chrome`, `edge`) или отключить чтение из браузера:
   ```env
   YTDLP_COOKIES_FROM_BROWSER=none
   ```

### Вариант 2 — Файл `cookies.txt` (для сервера / Docker)

Если задан `YTDLP_COOKIES_FILE`, он имеет **приоритет** над чтением из браузера.

1. Установи расширение **Get cookies.txt LOCALLY** (Chrome / Edge / Firefox).
2. Открой `vk.ru` / `vkvideo.ru` под аккаунтом, который состоит в беседе *(для сервера рекомендуется отдельный технический аккаунт)*.
3. Экспортируй cookies в формате **Netscape** и сохрани файл в корень проекта как `cookies.txt` *(файл уже в `.gitignore`)*.
4. Добавь в `.env`:
   ```env
   YTDLP_COOKIES_FILE=cookies.txt
   ```
5. Перезапусти бота.

> **Безопасность:** `cookies.txt` содержит активную сессию аккаунта VK — никогда не коммить его в git и не передавай третьим лицам.

---

## Запуск через Docker

В [Dockerfile](Dockerfile) уже установлен `ffmpeg` для `yt-dlp`, а `YTDLP_COOKIES_FROM_BROWSER` по умолчанию отключён (`none`).

1. Собери образ:
   ```bash
   docker build -t vk-resend-bot .
   ```
2. Запусти контейнер, смонтировав `.env`, `config.yaml` (и опционально `cookies.txt`):
   ```bash
   docker run -d --name vk-resend-bot --restart unless-stopped \
     --env-file .env \
     -v "$(pwd)/config.yaml:/app/config.yaml:ro" \
     -v "$(pwd)/cookies.txt:/app/cookies.txt:ro" \
     vk-resend-bot
   ```
   *(если `cookies.txt` не используется — убери строку `-v .../cookies.txt:...`)*.

---

## Тестирование

Запуск юнит-тестов (`pytest`):

```powershell
.venv\Scripts\python.exe -m pytest -v
```
