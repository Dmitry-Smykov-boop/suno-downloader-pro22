from app.database import normalize_database_url


def test_normalizes_neon_postgres_url():
    assert normalize_database_url("postgresql://user:pass@host/db?sslmode=require") == (
        "postgresql+psycopg://user:pass@host/db?sslmode=require"
    )


def test_normalizes_legacy_postgres_scheme():
    assert normalize_database_url("postgres://user:pass@host/db") == (
        "postgresql+psycopg://user:pass@host/db"
    )


def test_normalizes_psycopg2_scheme():
    assert normalize_database_url("postgresql+psycopg2://user:pass@host/db") == (
        "postgresql+psycopg://user:pass@host/db"
    )


def test_keeps_psycopg_v3_url():
    value = "postgresql+psycopg://user:pass@host/db"
    assert normalize_database_url(value) == value
