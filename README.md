# SUNO DOWNLOADER PRO

Веб-приложение для личной музыкальной библиотеки и импорта доступных пользователю аудиофайлов.
Стек: FastAPI, PostgreSQL, SQLAlchemy, Alembic, Jinja2, vanilla JS, Docker Compose.

## Возможности
- Регистрация первого администратора через одноразовую команду `create-admin`.
- Вход в админ-панель, управление пользователями и библиотекой.
- Добавление публичных ссылок Suno в общую библиотеку: `https://suno.com/s/CODE`, `https://www.suno.com/s/CODE`, `https://suno.com/song/ID`, `https://suno.com/playlist/ID` (без обхода авторизации; регистрация не нужна).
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
платные ограничения или лимиты Suno. Публичная ссылка добавляется в библиотеку как
карточка-ссылка. Чтобы получить аудио, импортируйте официальный экспорт Suno или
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


## Версия 3.6 (исправления)
См. `V3_6_FIXED_CHANGELOG.md`. Кратко: короткие ссылки `/s/` принимаются,
все таблицы и внешние ключи явно находятся в схеме `suno_app`, миграции и модели согласованы.

## Тесты
```bash
pip install -r requirements.txt pytest
MEDIA_DIR=/tmp/media DATABASE_URL=postgresql+psycopg://user:pass@localhost/db pytest -q tests
```
Тесты ссылок (`tests/test_suno_links.py`) и схемы (`tests/test_models_schema.py`) не требуют сети.
Для проверки миграций используйте пустую базу PostgreSQL: `alembic upgrade head`, затем `alembic check`.
