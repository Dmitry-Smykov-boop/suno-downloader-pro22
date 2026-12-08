# Деплой SUNO DOWNLOADER PRO: Neon + Render

## Neon
1. Создайте проект в Neon.
2. Откройте Connect и скопируйте PostgreSQL connection string.
3. В Render задайте `DATABASE_URL`, заменив префикс `postgresql://` на
   `postgresql+psycopg://` и добавив `?sslmode=require` (если параметр ещё не указан).
4. Не публикуйте connection string и не коммитьте `.env`.

## Render
1. Загрузите содержимое проекта в GitHub (без `.env`).
2. В Render выберите New → Blueprint и подключите репозиторий с `render.yaml`.
3. Укажите Neon URL в переменной `DATABASE_URL`.
4. Запустите деплой. При старте выполняются Alembic migrations.
5. После деплоя откройте Shell сервиса и выполните:
   `python -m app.cli create-admin --email YOUR_EMAIL`
6. Введите значение `ADMIN_BOOTSTRAP_TOKEN` из Environment. Сохраните выданный временный пароль.
7. Откройте публичный URL Render и войдите.

## Хранение аудио
`render.yaml` подключает Persistent Disk по пути `/var/data`, потому что файловая
система обычного Render-сервиса эфемерна. Для диска нужен поддерживаемый платный
план. Если используете бесплатный сервис, локально загруженные аудиофайлы могут
исчезать при перезапуске/деплое — для production потребуется persistent disk
или S3-совместимое объектное хранилище.

## Проверка
- `https://ВАШ-СЕРВИС.onrender.com/health` должен вернуть `{"status":"ok"}`.
- Загрузите тестовый аудиофайл и проверьте его воспроизведение после перезапуска.

Важно: проект сохраняет ссылки Suno как закладки, но не извлекает скрытые аудиопотоки.
Загружайте официальные экспорты и аудио, к которым у вас есть права и прямой доступ.


## Важно: формат DATABASE_URL

Приложение использует установленный драйвер PostgreSQL `psycopg` v3. В `app/database.py`
автоматически нормализуются стандартные URL Neon/Render вида `postgresql://...`,
`postgres://...` и старый `postgresql+psycopg2://...` в `postgresql+psycopg://...`.
Не нужно устанавливать `psycopg2`. После обновления кода сделайте новый Deploy.

## Если при запуске появляется `DuplicateTable: relation "users" already exists`

Это означает, что таблица уже есть в Neon, но Alembic ещё не записал начальную
ревизию в `alembic_version` (например, база была создана предыдущей версией
приложения или миграция запускалась раньше). Новые миграции проверяют наличие
таблиц, колонок и индексов: совместимые существующие объекты сохраняются,
отсутствующие создаются. Если структура существующей таблицы несовместима,
миграция остановится с перечнем недостающих колонок — данные не удаляются.

Обновите проект целиком из нового архива и выполните Deploy latest commit в
Render. Не удаляйте таблицы, не очищайте Neon и не выполняйте `alembic stamp`
вручную. После деплоя проверьте лог запуска: ожидается успешное завершение
`alembic upgrade head`, затем запуск Uvicorn.

## Изоляция таблиц в Neon

Приложение хранит свои таблицы в отдельной PostgreSQL-схеме `suno_app`, а не в
`public`. Это важно, если в `public` уже есть таблицы других проектов. При
подключении приложение создаёт схему при необходимости и устанавливает
`search_path` в `suno_app, public`. Существующие таблицы `public.users` и другие
таблицы не удаляются, не переименовываются и не изменяются.

При необходимости имя схемы можно изменить переменной Render `APP_DB_SCHEMA`,
но обычно оставляйте значение `suno_app`. После деплоя таблицы SUNO DOWNLOADER PRO
и `alembic_version` должны находиться в схеме `suno_app`.

Для проверки выполните в Neon SQL Editor:

```sql
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_schema IN ('public', 'suno_app')
ORDER BY table_schema, table_name;
```


### PostgreSQL schema isolation (V3.4)

The application stores its tables in the dedicated PostgreSQL schema `suno_app`
by default. The connection hook creates that schema and sets `search_path` while
the DBAPI connection is in autocommit mode. This is intentional: otherwise the
initial `CREATE SCHEMA` / `SET search_path` statements can be rolled back when
SQLAlchemy returns a connection to the pool, and Alembic may accidentally inspect
`public.users` (which can belong to another application). You can override the
schema with `APP_DB_SCHEMA` using a simple PostgreSQL identifier. Do not delete
or rename existing `public` tables.


## V3.5: публичная общая библиотека
Вход и регистрация больше не требуются. Главная страница открывает общую библиотеку.
Все посетители могут загружать аудио/ZIP, добавлять ссылки, слушать и скачивать.
Анонимное редактирование и удаление отключены.
Приложение использует отдельную PostgreSQL-схему `suno_app`; переменная `APP_DB_SCHEMA`
необязательна (по умолчанию `suno_app`). Таблицы `public` не затрагиваются.


## V3.6: Audio Importer и объектное хранилище

Для MP3/WAV загрузок задайте `MAX_UPLOAD_MB`. По умолчанию файлы сохраняются в `MEDIA_DIR`.
Для S3-compatible bucket задайте `S3_BUCKET`, `S3_ENDPOINT_URL` (если провайдер не AWS),
`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`.
Ключи задавайте только в Render Environment, не в репозитории.

Установите `LIBRARY_ADMIN_TOKEN` (Render может сгенерировать случайное значение).
Для административного изменения/удаления API передавайте его в заголовке `X-Admin-Token`.
Не включайте этот токен в публичный frontend.
После обновления V3.5 миграция `0004_audio_library` добавит поля длительности, формата
и backend-хранилища в `suno_app.tracks`; существующие записи и `public.*` не затрагиваются.
