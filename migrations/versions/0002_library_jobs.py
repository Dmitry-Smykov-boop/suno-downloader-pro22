from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0002_library_jobs"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _ensure_column(table: str, column: sa.Column) -> None:
    inspector = inspect(op.get_bind())
    existing = {item["name"] for item in inspector.get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def _ensure_index(name: str, table: str, columns: list[str]) -> None:
    inspector = inspect(op.get_bind())
    if not any(index["name"] == name for index in inspector.get_indexes(table)):
        op.create_index(name, table, columns)


def upgrade():
    inspector = inspect(op.get_bind())
    if not inspector.has_table("tracks"):
        raise RuntimeError("Cannot apply library migration: table 'tracks' does not exist.")
    _ensure_column("tracks", sa.Column("cover_name", sa.String(500), nullable=True))
    _ensure_column("tracks", sa.Column("lyrics", sa.Text(), nullable=True))
    _ensure_column("tracks", sa.Column("tags", sa.String(500), nullable=True))

    inspector = inspect(op.get_bind())
    if not inspector.has_table("import_jobs"):
        op.create_table(
            "import_jobs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("archive_name", sa.String(500), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
            sa.Column("imported_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_text", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
    else:
        existing = {column["name"] for column in inspector.get_columns("import_jobs")}
        required = {"id", "owner_id", "archive_name", "status", "imported_count", "error_text", "created_at"}
        missing = required - existing
        if missing:
            raise RuntimeError(f"Existing table 'import_jobs' is incompatible; missing columns: {', '.join(sorted(missing))}.")
    _ensure_index("ix_import_jobs_owner_id", "import_jobs", ["owner_id"])
    _ensure_index("ix_import_jobs_status", "import_jobs", ["status"])


def downgrade():
    op.drop_table("import_jobs")
    op.drop_column("tracks", "tags")
    op.drop_column("tracks", "lyrics")
    op.drop_column("tracks", "cover_name")
