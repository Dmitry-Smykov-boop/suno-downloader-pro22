import os
import re
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def normalize_database_url(value: str) -> str:
    """Normalize PostgreSQL URL for the installed driver."""
    value = (value or "").strip()
    if value.startswith("postgres://"):
        return "postgresql+psycopg2://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg2://" + value[len("postgresql://"):]
    if value.startswith("postgresql+psycopg2://"):
        return value
    return value


DATABASE_URL = normalize_database_url(
    os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://neondb_owner:npg_JPZXHTD9I1yM@ep-lingering-firefly-bdwyo6yf-pooler.c-8.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
    )
)

APP_DB_SCHEMA = os.getenv("APP_DB_SCHEMA", "suno_app").strip()
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", APP_DB_SCHEMA):
    raise ValueError("APP_DB_SCHEMA must be a simple PostgreSQL schema identifier")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@event.listens_for(engine, "connect")
def _set_application_schema(dbapi_connection, connection_record):
    """Set the app-owned schema on each PostgreSQL connection."""
    if engine.dialect.name != "postgresql":
        return
    previous_autocommit = dbapi_connection.autocommit
    cursor = None
    try:
        dbapi_connection.autocommit = True
        cursor = dbapi_connection.cursor()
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