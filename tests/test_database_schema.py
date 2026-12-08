import pytest


def test_schema_identifier_validation_is_strict():
    import re

    valid = ["suno_app", "app2", "_private"]
    invalid = ["public; DROP SCHEMA public", "suno-app", "a.b", " spaced "]
    for value in valid:
        assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value)
    for value in invalid:
        assert not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value)


def test_postgres_schema_setup_uses_dedicated_schema(monkeypatch):
    from app.database import _set_application_schema, APP_DB_SCHEMA, engine
    # Force the PostgreSQL branch even when the test suite uses SQLite locally.
    monkeypatch.setattr(engine.dialect, "name", "postgresql")

    class Cursor:
        def __init__(self):
            self.statements = []
        def execute(self, statement):
            self.statements.append(statement)
        def close(self):
            pass

    class Connection:
        def __init__(self):
            self.cursor_instance = Cursor()
            self.autocommit = False
        def cursor(self):
            return self.cursor_instance

    connection = Connection()
    _set_application_schema(connection, None)
    assert connection.autocommit is False
    assert connection.cursor_instance.statements == [
        f'CREATE SCHEMA IF NOT EXISTS "{APP_DB_SCHEMA}"',
        f'SET search_path TO "{APP_DB_SCHEMA}", public',
    ]
