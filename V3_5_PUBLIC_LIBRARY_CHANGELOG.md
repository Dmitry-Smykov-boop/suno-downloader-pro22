# SUNO DOWNLOADER PRO V3.5 — Public Shared Library

## User-facing changes
- Removed mandatory login, registration, password reset and logout flows.
- `/` opens the library directly.
- All visitors see the same shared track collection.
- Visitors can add Suno links and upload audio/ZIP exports.
- Visitors can play and download tracks.
- Public editing and deletion are disabled to prevent anonymous vandalism.
- Old `/login`, `/register`, `/forgot-password`, `/reset-password`, `/logout` and `/admin` URLs redirect to `/`.

## Database changes
- All SQLAlchemy models explicitly belong to PostgreSQL schema `suno_app`.
- Alembic initial/library/events migrations explicitly inspect and create objects in `suno_app`.
- Alembic version table is stored in `suno_app`.
- The app retains one internal technical User row solely for compatibility with existing `owner_id` foreign keys and import/event records. No visitor account or session is created.
- Existing `public.users` is not used or modified.
- Existing `suno_app` rows are retained; migrations create missing objects and add missing library columns.

## Important
This is a public write-enabled library. Anyone can upload files and add links. Uploads are rate-limited per IP in-process; for production, add a CDN/WAF limit and consider CAPTCHA/quota controls. Render persistent disk remains required for uploaded media.
