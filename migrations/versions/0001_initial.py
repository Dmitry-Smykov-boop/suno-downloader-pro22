from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from app.database import APP_DB_SCHEMA

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def _has_table(name):
    return inspect(op.get_bind()).has_table(name, schema=APP_DB_SCHEMA)


def upgrade():
    if not _has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(255), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            schema=APP_DB_SCHEMA,
        )
    if not _has_table("tracks"):
        op.create_table(
            "tracks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey(f"{APP_DB_SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("artist", sa.String(200), nullable=True),
            sa.Column("source_url", sa.Text(), nullable=True),
            sa.Column("file_name", sa.String(500), nullable=True),
            sa.Column("mime_type", sa.String(120), nullable=True),
            sa.Column("file_size", sa.BigInteger(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            schema=APP_DB_SCHEMA,
        )
    inspector = inspect(op.get_bind())
    indexes = {i["name"] for i in inspector.get_indexes("tracks", schema=APP_DB_SCHEMA)}
    if "ix_tracks_owner_id" not in indexes:
        op.create_index("ix_tracks_owner_id", "tracks", ["owner_id"], schema=APP_DB_SCHEMA)


def downgrade():
    op.drop_table("tracks", schema=APP_DB_SCHEMA)
    op.drop_table("users", schema=APP_DB_SCHEMA)
