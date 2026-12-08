# V3.3 — Neon schema isolation

- The existing Neon `public.users` table has columns `user_id`, `balance`, `registered_at`, `last_active`, `referred_by`, `referral_code`, and `username`; it is not the SUNO DOWNLOADER PRO user table.
- The application now creates and uses a dedicated PostgreSQL schema named `suno_app` by default.
- Alembic uses the same SQLAlchemy engine/search path as the application and stores `alembic_version` in `suno_app`.
- Existing objects in `public` are left untouched. No table is dropped, renamed, or altered by this isolation change.
- Override the schema only if needed with `APP_DB_SCHEMA` in Render Environment. Default: `suno_app`.

Validation performed for this package: Python compileall and AST syntax checks. A live Neon/Render deployment was not available; full PostgreSQL integration tests must be confirmed by the next Render deployment.
