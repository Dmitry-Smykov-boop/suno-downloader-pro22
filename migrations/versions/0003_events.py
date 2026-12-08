from alembic import op
import sqlalchemy as sa
revision = "0003_events"
down_revision = "0002_library_jobs"
branch_labels = None
depends_on = None
def upgrade():
    op.create_table("track_events", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False), sa.Column("track_id", sa.Integer(), sa.ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False), sa.Column("event_type", sa.String(30), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_track_events_owner_id", "track_events", ["owner_id"])
    op.create_index("ix_track_events_track_id", "track_events", ["track_id"])
    op.create_index("ix_track_events_event_type", "track_events", ["event_type"])
def downgrade():
    op.drop_table("track_events")
