# V3.8 Complete Asset Downloader

See `V3_8_CHANGELOG.md`. Public audio resolution works only when Suno exposes a direct public media URL in anonymous page metadata. Complete Asset Pack is available at `/api/tracks/{id}/asset-pack`.

# SUNO DOWNLOADER PRO

Веб-приложение для личной музыкальной библиотеки и импорта доступных пользователю аудиофайлов.
Стек: FastAPI, PostgreSQL, SQLAlchemy, Alembic, Jinja2, vanilla JS, Docker Compose.

## Возможности
- Регистрация первого администратора через одноразовую команду `create-admin`.
- Вход в админ-панель, управление пользователями и библиотекой.
- Импорт публичных ссылок Suno с анонимным получением доступных Open Graph/JSON-LD метаданных, обложки и публично отображаемого текста песни.
- Загрузка собственных экспортированных MP3/WAV/M4A/FLAC файлов.
- Массовая загрузка нескольких файлов и ZIP-архивов.
- Поиск, фильтрация, встроенный аудиоплеер и скачивание собственных загруженных файлов.
- Импорт локальных JSON/CSV-метаданных и обложек из ZIP-архива.
- Статистика проигрываний/скачиваний и история импортов в админ-панели.
- Ограничение частоты чувствительных запросов и инструмент резервного копирования.
- PostgreSQL, миграции Alembic, Docker Compose.
- Хранение файлов в `data/media`, метаданных — в PostgreSQL.

## Важное ограничение
Проект не извлекает скрытые аудиопотоки, не обходит DRM, авторизацию, CAPTCHA,
платные ограничения или лимиты Suno. Публичная ссылка обрабатывается без авторизации: сервис читает только публичную HTML-страницу и доступные метаданные. Чтобы получить аудио, импортируйте официальный экспорт Suno или
файл, на который у вас есть права и прямой доступ. Cookie Suno не запрашиваются
и не хранятся. Для интеграции с официально разрешённым API заполните адаптер
`app/providers/suno.py` после проверки условий и доступности такого API.

## Быстрый запуск (Docker)
1. Установите Docker Desktop.
2. Скопируйте `.env.example` в `.env` и измените `SECRET_KEY` и `ADMIN_BOOTSTRAP_TOKEN`.
3. В терминале из папки проекта:
   ```bash
   docker compose up --build -d
   docker compose exec web python -m app.cli create-admin --email admin@example.com
   ```
4. Откройте http://localhost:8000 и войдите созданными данными.
   Пароль будет выведен командой в терминал один раз.
5. Для просмотра логов: `docker compose logs -f web`.

## Локальный запуск без Docker
Требуется Python 3.11+ и PostgreSQL 15+.
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env
alembic upgrade head
python -m app.cli create-admin --email admin@example.com
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Переменные окружения
См. `.env.example`. Не публикуйте `.env`, резервные копии базы и папку `data/`.

## Развёртывание
Для VPS используйте HTTPS reverse proxy (например, Caddy или Nginx), закрытый порт PostgreSQL,
регулярные резервные копии БД и каталога `data/media`. Не выставляйте `8000` наружу без TLS.

## Структура
- `app/main.py` — маршруты и веб-интерфейс
- `app/models.py` — модели SQLAlchemy
- `app/security.py` — пароли и сессии
- `app/providers/suno.py` — безопасная точка расширения Suno
- `app/templates/` — интерфейс
- `alembic.ini`, `migrations/` — миграции
- `docker-compose.yml` — PostgreSQL + приложение

## Расширенные функции (версия 2)
- Самостоятельная регистрация пользователей.
- Сброс пароля по email (нужно настроить SMTP_* и PUBLIC_BASE_URL).
- Редактирование названия, исполнителя, тегов, текста песни и обложки.
- PostgreSQL-очередь для фоновой обработки ZIP-архивов.
- Поиск по названию, исполнителю и тегам.

После обновления выполните `alembic upgrade head` (в Docker это происходит при старте).


## Импорт экспорта и метаданных
Соберите ZIP из аудиофайлов, `catalog.json`/`catalog.csv` (если метаданные доступны в вашем экспорте) и изображений обложек. Парсер извлекает только локальные файлы архива; удалённые URL не скачиваются. Сопоставление метаданных и обложек выполняется по ID или названию файла. Если в вашем официальном экспорте нет JSON/CSV или отдельных картинок, эти поля можно заполнить в редакторе трека.

## Статистика и защита
Админ-панель показывает пользователей, треки, задания импорта и историю событий проигрывания/скачивания. Ограничения частоты запросов работают в памяти одного экземпляра приложения; для нескольких Render-инстансов включите дополнительную защиту на уровне CDN/WAF.

## Резервное копирование
Выполните `python -m app.backup` в Shell сервиса. Скрипт создаёт архив PostgreSQL + медиа. Для внешней копии задайте `S3_BACKUP_BUCKET`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` и `AWS_DEFAULT_REGION`. Настройте lifecycle/retention на стороне S3. Для реальной защиты храните копию вне Render Persistent Disk.


## Проверки
Базовая проверка синтаксиса: `python -m compileall -q app migrations`. Тест сопоставления метаданных: `python -m unittest discover -s tests`.


PostgreSQL: таблицы приложения размещаются в отдельной схеме `suno_app` (переменная Render `APP_DB_SCHEMA`, по умолчанию `suno_app`), чтобы не конфликтовать с таблицами других приложений в `public`.


### PostgreSQL schema isolation (V3.4)

The application stores its tables in the dedicated PostgreSQL schema `suno_app`
by default. The connection hook creates that schema and sets `search_path` while
the DBAPI connection is in autocommit mode. This is intentional: otherwise the
initial `CREATE SCHEMA` / `SET search_path` statements can be rolled back when
SQLAlchemy returns a connection to the pool, and Alembic may accidentally inspect
`public.users` (which can belong to another application). You can override the
schema with `APP_DB_SCHEMA` using a simple PostgreSQL identifier. Do not delete
or rename existing `public` tables.


## Публичный режим (V3.5)
Веб-сайт работает без регистрации, входа, паролей и пользовательских сессий.
Все посетители используют одну общую библиотеку: загружают аудио/ZIP, добавляют
ссылки Suno и видят, редактируют или удаляют общие записи. Это означает, что
любой посетитель может также изменить или удалить общедоступный трек.
Для приватной библиотеки этот режим использовать нельзя.
Данные приложения и таблицы Alembic размещаются в отдельной схеме PostgreSQL
`suno_app`, чтобы не затрагивать `public.users`
другого приложения. Внутренний технический владелец используется только для
сохранения совместимости с прежними связями `owner_id`; входа для него нет.


## V3.6 — публичные ссылки и Audio Importer

- Поддерживаются HTTPS URL `suno.com/s/{code}`, `/song/{id}` и `/playlist/{id}`; query-параметры удаляются при нормализации.
- Публичная ссылка создаёт карточку, но не считается прямым MP3 URL и не используется для извлечения закрытого аудио.
- API: `POST /api/tracks/link`, `POST /api/tracks/upload`, `POST /api/tracks/{id}/audio`,
  `GET /api/tracks`, `GET /api/tracks/{id}`, `GET /api/tracks/{id}/download`,
  `PATCH /api/tracks/{id}` и `DELETE /api/tracks/{id}`.
- MP3/WAV API importer проверяет сигнатуру/структуру и метаданные через Mutagen; извлекает длительность, название, исполнителя и ID3 cover.
- Загрузку можно прикрепить к карточке ссылки через кнопку в карточке трека.
- Все таблицы приложения и `alembic_version` находятся в `suno_app`; миграция `0004_audio_library` добавляет аудио-метаданные и backend storage поля.
- Локальное хранилище использует `MEDIA_DIR`; для S3-совместимого хранилища задайте `S3_BUCKET`, `S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`.
- Изменение/удаление API закрыто `LIBRARY_ADMIN_TOKEN` через заголовок `X-Admin-Token`. Если токен не задан, операции закрыты.
- Публичные посетители по-прежнему могут просматривать, добавлять ссылки и загружать аудио, но не могут редактировать/удалять записи.

### Обновление V3.5 → V3.6

1. Сделайте резервную копию Neon и `MEDIA_DIR` / S3 bucket.
2. Обновите код и переменные окружения, сохранив прежний `DATABASE_URL` и `APP_DB_SCHEMA=suno_app`.
3. Установите зависимости и выполните `alembic upgrade head` (Render запускает миграции по Docker entrypoint/start command).
4. Проверьте `/health`, `/api/tracks` и загрузите тестовый MP3/WAV.
5. Для постоянного хранения на Render используйте Persistent Disk либо настройте S3 bucket. Не используйте эфемерный диск для единственной копии аудио.


### Ручное заполнение метаданных
В форме добавления Suno-ссылки можно указать название, автора и загрузить JPEG/PNG/WebP обложку (до 8 МБ). API `POST /api/tracks/link` также принимает `title` и `artist`.

### Административный API
Для `PATCH /api/tracks/{id}` и `DELETE /api/tracks/{id}` передавайте заголовок `X-Admin-Token: <LIBRARY_ADMIN_TOKEN>`. Не помещайте административный токен в JavaScript или публичную страницу.


### Official Suno WAV workflow
1. Add a public `suno.com/s/...` or `suno.com/song/...` link.
2. On the resulting track card, select **Open Suno for official WAV**.
3. On Suno, use **More Actions → Download → WAV** if Suno offers it for your account and track.
4. Return to this library and attach the downloaded `.wav` file to the same track card.

The application does not extract audio from Suno pages or bypass Suno's download controls. A public share URL is not a direct MP3/WAV URL.

## V3.7 — Public Link Enrichment

- `GET /api/suno/preview?url=https://suno.com/s/...` проверяет публичную страницу и возвращает доступные title, artist, description, cover URL и lyrics.
- `POST /api/tracks/link` и форма `/import/link` автоматически сохраняют доступные публичные метаданные. Поля title/artist и собственная обложка могут переопределять найденные значения.
- Обложка загружается только с HTTPS-хостов Suno CDN из allowlist, проверяется Pillow и сохраняется в настроенное хранилище.
- HTML-загрузка ограничена 3 МБ, обложка — 8 МБ; редиректы ограничены и проверяются по allowlist.
- Если Suno не отдаёт метаданные анонимно, ссылка всё равно сохраняется, а поля можно заполнить вручную.
- Публичная страница не считается прямым аудиофайлом. MP3/WAV можно скачать из библиотеки только после импорта доступного файла.
- Новая миграция не нужна: используются существующие поля `tracks.title`, `artist`, `lyrics`, `tags`, `cover_name`.

### Обновление V3.6.1 → V3.7

1. Сделайте резервную копию Neon и хранилища.
2. Обновите код из архива V3.7, сохранив `DATABASE_URL`, `APP_DB_SCHEMA=suno_app` и настройки S3/диска.
3. Render/Docker установит новую зависимость `httpx`; миграция схемы не требуется.
4. Проверьте `/health`, затем `GET /api/suno/preview?url=...` с публичной ссылкой Suno.
5. Если метаданные не возвращаются анонимно, сохраните ссылку вручную или заполните название/автора/обложку самостоятельно.
