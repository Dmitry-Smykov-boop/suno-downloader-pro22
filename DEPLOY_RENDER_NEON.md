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
