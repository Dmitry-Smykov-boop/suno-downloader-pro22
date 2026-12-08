from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_events"
down_revision = "0002_library_jobs"
branch_labels = None
depends_on = None


def upgrade():
    inspector = inspect(op.get_bind())
    if not inspector.has_table("track_events"):
        op.create_table(
            "track_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("track_id", sa.Integer(), sa.ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_type", sa.String(30), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
    else:
        existing = {column["name"] for column in inspector.get_columns("track_events")}
        required = {"id", "owner_id", "track_id", "event_type", "created_at"}
        missing = required - existing
        if missing:
            raise RuntimeError(f"Existing table 'track_events' is incompatible; missing columns: {', '.join(sorted(missing))}.")

    inspector = inspect(op.get_bind())
    indexes = {index["name"] for index in inspector.get_indexes("track_events")}
    for name, column in (
        ("ix_track_events_owner_id", "owner_id"),
        ("ix_track_events_track_id", "track_id"),
        ("ix_track_events_event_type", "event_type"),
    ):
        if name not in indexes:
            op.create_index(name, "track_events", [column])


def downgrade():
    op.drop_table("track_events")
