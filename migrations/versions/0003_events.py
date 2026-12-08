from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from app.database import APP_DB_SCHEMA

revision = "0003_events"
down_revision = "0002_library_jobs"
branch_labels = None
depends_on = None


def upgrade():
    inspector = inspect(op.get_bind())
    if not inspector.has_table("track_events", schema=APP_DB_SCHEMA):
        op.create_table(
            "track_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey(f"{APP_DB_SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("track_id", sa.Integer(), sa.ForeignKey(f"{APP_DB_SCHEMA}.tracks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_type", sa.String(30), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            schema=APP_DB_SCHEMA,
        )
    indexes = {i["name"] for i in inspect(op.get_bind()).get_indexes("track_events", schema=APP_DB_SCHEMA)}
    for name, column in (
        ("ix_track_events_owner_id", "owner_id"),
        ("ix_track_events_track_id", "track_id"),
        ("ix_track_events_event_type", "event_type"),
    ):
        if name not in indexes:
            op.create_index(name, "track_events", [column], schema=APP_DB_SCHEMA)


def downgrade():
    op.drop_table("track_events", schema=APP_DB_SCHEMA)
