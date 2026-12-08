"""Audio metadata and storage backend fields."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from app.database import APP_DB_SCHEMA

revision = "0004_audio_library"
down_revision = "0003_events"
branch_labels = None
depends_on = None

def upgrade():
    insp = inspect(op.get_bind())
    if not insp.has_table("tracks", schema=APP_DB_SCHEMA):
        raise RuntimeError(f"Missing {APP_DB_SCHEMA}.tracks; refusing to create an unrelated schema layout")
    cols = {c["name"] for c in insp.get_columns("tracks", schema=APP_DB_SCHEMA)}
    additions = [
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("audio_format", sa.String(20), nullable=True),
        sa.Column("source_type", sa.String(30), nullable=False, server_default="upload"),
        sa.Column("storage_backend", sa.String(20), nullable=False, server_default="local"),
        sa.Column("cover_storage_backend", sa.String(20), nullable=False, server_default="local"),
    ]
    for col in additions:
        if col.name not in cols:
            op.add_column("tracks", col, schema=APP_DB_SCHEMA)
    # Preserve the source distinction for records created by V3.5 before this field existed.
    op.execute(sa.text(f'UPDATE "{APP_DB_SCHEMA}"."tracks" SET source_type = :kind WHERE source_url IS NOT NULL').bindparams(kind="suno_link"))
    op.execute(sa.text(f'UPDATE "{APP_DB_SCHEMA}"."tracks" SET audio_format = lower(regexp_replace(file_name, :pattern, :replacement)) WHERE file_name IS NOT NULL AND audio_format IS NULL').bindparams(pattern=r"^.*\.", replacement=""))
    insp = inspect(op.get_bind())
    indexes = {i["name"] for i in insp.get_indexes("tracks", schema=APP_DB_SCHEMA)}
    if "ix_tracks_source_type" not in indexes:
        op.create_index("ix_tracks_source_type", "tracks", ["source_type"], schema=APP_DB_SCHEMA)

def downgrade():
    op.drop_index("ix_tracks_source_type", table_name="tracks", schema=APP_DB_SCHEMA)
    for name in ("cover_storage_backend", "storage_backend", "source_type", "audio_format", "duration_seconds"):
        op.drop_column("tracks", name, schema=APP_DB_SCHEMA)
