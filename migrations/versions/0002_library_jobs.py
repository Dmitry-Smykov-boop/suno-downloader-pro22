from alembic import op
import sqlalchemy as sa
revision = "0002_library_jobs"
down_revision = "0001_initial"
branch_labels = None
depends_on = None
def upgrade():
    op.add_column("tracks", sa.Column("cover_name", sa.String(500), nullable=True))
    op.add_column("tracks", sa.Column("lyrics", sa.Text(), nullable=True))
    op.add_column("tracks", sa.Column("tags", sa.String(500), nullable=True))
    op.create_table("import_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("archive_name", sa.String(500), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
        sa.Column("imported_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_import_jobs_owner_id", "import_jobs", ["owner_id"])
    op.create_index("ix_import_jobs_status", "import_jobs", ["status"])
def downgrade():
    op.drop_table("import_jobs")
    op.drop_column("tracks", "tags")
    op.drop_column("tracks", "lyrics")
    op.drop_column("tracks", "cover_name")
