import os
import re
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def normalize_database_url(value: str) -> str:
    """Force PostgreSQL URLs to use the installed psycopg v3 driver."""
    value = (value or "").strip()
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value[len("postgresql://"):]
    if value.startswith("postgresql+psycopg2://"):
        return "postgresql+psycopg://" + value[len("postgresql+psycopg2://"):]
    return value


DATABASE_URL = normalize_database_url(
    os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://suno:suno_change_me@localhost:5432/suno",
    )
)
# Keep this application isolated from unrelated tables in the Neon public schema.
# In the reported database, public.users belongs to another application and has
# columns such as user_id/balance/referral_code rather than this app's user model.
APP_DB_SCHEMA = os.getenv("APP_DB_SCHEMA", "suno_app").strip()
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", APP_DB_SCHEMA):
    raise ValueError("APP_DB_SCHEMA must be a simple PostgreSQL schema identifier")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@event.listens_for(engine, "connect")
def _set_application_schema(dbapi_connection, connection_record):
    """Create and select the app-owned schema on each PostgreSQL connection."""
    if engine.dialect.name != "postgresql":
        return
    # psycopg starts with autocommit disabled. DDL/SET executed here would
    # otherwise belong to an implicit transaction that SQLAlchemy rolls back
    # when the connection is returned to the pool. That rollback silently
    # restores the default search_path (usually "$user", public), causing
    # Alembic to inspect public.users instead of suno_app.users.
    previous_autocommit = dbapi_connection.autocommit
    cursor = None
    try:
        dbapi_connection.autocommit = True
        cursor = dbapi_connection.cursor()
        # APP_DB_SCHEMA is restricted to safe identifier characters above.
        cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{APP_DB_SCHEMA}"')
        cursor.execute(f'SET search_path TO "{APP_DB_SCHEMA}", public')
    finally:
        if cursor is not None:
            cursor.close()
        dbapi_connection.autocommit = previous_autocommit
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
