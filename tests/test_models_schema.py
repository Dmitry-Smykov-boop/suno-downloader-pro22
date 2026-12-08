from app.database import APP_DB_SCHEMA
from app import models  # noqa: F401  (registers tables on Base.metadata)
from app.database import Base


def test_every_table_is_in_the_app_schema():
    tables = list(Base.metadata.tables.values())
    assert {t.name for t in tables} == {"users", "tracks", "import_jobs", "track_events"}
    for table in tables:
        assert table.schema == APP_DB_SCHEMA, table.name


def test_every_foreign_key_points_into_the_app_schema():
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            assert fk.column.table.schema == APP_DB_SCHEMA, (table.name, fk.target_fullname)
            assert fk.target_fullname.startswith(f"{APP_DB_SCHEMA}.")
