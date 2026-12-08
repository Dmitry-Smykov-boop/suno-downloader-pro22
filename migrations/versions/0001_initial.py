from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def _ensure_existing_columns(table_name: str, required: set[str]) -> bool:
    """Return True when the table already exists; reject incompatible schemas."""
    bind = op.get_bind()
    inspector = inspect(bind)
    if not inspector.has_table(table_name):
        return False
    existing = {column["name"] for column in inspector.get_columns(table_name)}
    missing = required - existing
    if missing:
        raise RuntimeError(
            f"Existing table '{table_name}' has an incompatible schema; "
            f"missing columns: {', '.join(sorted(missing))}. "
            "No tables were dropped or overwritten."
        )
    return True


def _ensure_index(name: str, table: str, columns: list[str]) -> None:
    inspector = inspect(op.get_bind())
    if not any(index["name"] == name for index in inspector.get_indexes(table)):
        op.create_index(name, table, columns)


def upgrade():
    users_columns = {"id", "email", "password_hash", "is_admin", "is_active", "created_at"}
    if not _ensure_existing_columns("users", users_columns):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(255), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )

    tracks_columns = {
        "id", "owner_id", "title", "artist", "source_url", "file_name",
        "mime_type", "file_size", "notes", "created_at",
    }
    if not _ensure_existing_columns("tracks", tracks_columns):
        op.create_table(
            "tracks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("artist", sa.String(200), nullable=True),
            sa.Column("source_url", sa.Text(), nullable=True),
            sa.Column("file_name", sa.String(500), nullable=True),
            sa.Column("mime_type", sa.String(120), nullable=True),
            sa.Column("file_size", sa.BigInteger(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
    _ensure_index("ix_tracks_owner_id", "tracks", ["owner_id"])


def downgrade():
    op.drop_table("tracks")
    op.drop_table("users")
