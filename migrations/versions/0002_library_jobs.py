from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from app.database import APP_DB_SCHEMA

revision = "0002_library_jobs"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _inspector():
    return inspect(op.get_bind())


def upgrade():
    inspector = _inspector()
    if not inspector.has_table("tracks", schema=APP_DB_SCHEMA):
        raise RuntimeError(f"Missing {APP_DB_SCHEMA}.tracks; run the initial migration first.")
    existing = {c["name"] for c in inspector.get_columns("tracks", schema=APP_DB_SCHEMA)}
    for column in (
        sa.Column("cover_name", sa.String(500), nullable=True),
        sa.Column("lyrics", sa.Text(), nullable=True),
        sa.Column("tags", sa.String(500), nullable=True),
    ):
        if column.name not in existing:
            op.add_column("tracks", column, schema=APP_DB_SCHEMA)

    if not _inspector().has_table("import_jobs", schema=APP_DB_SCHEMA):
        op.create_table(
            "import_jobs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey(f"{APP_DB_SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("archive_name", sa.String(500), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
            sa.Column("imported_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_text", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            schema=APP_DB_SCHEMA,
        )
    indexes = {i["name"] for i in _inspector().get_indexes("import_jobs", schema=APP_DB_SCHEMA)}
    for name, cols in (("ix_import_jobs_owner_id", ["owner_id"]), ("ix_import_jobs_status", ["status"])):
        if name not in indexes:
            op.create_index(name, "import_jobs", cols, schema=APP_DB_SCHEMA)


def downgrade():
    op.drop_table("import_jobs", schema=APP_DB_SCHEMA)
    for col in ("tags", "lyrics", "cover_name"):
        op.drop_column("tracks", col, schema=APP_DB_SCHEMA)
