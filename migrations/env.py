from logging.config import fileConfig
from alembic import context
from app.database import Base, DATABASE_URL, APP_DB_SCHEMA, engine
from app import models

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def include_name(name, type_, parent_names):
    """Only the application's own schema is managed by these migrations.
    Other schemas (for example the shared public schema) are never compared or changed."""
    if type_ == "schema":
        return name == APP_DB_SCHEMA
    if type_ == "table" and parent_names.get("schema_name") is None:
        return False
    return True


def run_migrations_offline():
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=APP_DB_SCHEMA,
        include_schemas=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    # Reuse the application's engine so Alembic gets the same isolated
    # search_path (suno_app, public) as normal application queries.
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=APP_DB_SCHEMA,
            include_schemas=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
