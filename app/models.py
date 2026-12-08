"""SQLAlchemy models. Every table lives in the dedicated PostgreSQL schema APP_DB_SCHEMA
(default "suno_app"). Schema is set explicitly per table and per foreign key, so nothing
depends on a global metadata default and nothing can resolve to public.* by accident."""
from sqlalchemy import String, Boolean, DateTime, ForeignKey, Text, BigInteger, Integer, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base, APP_DB_SCHEMA

SCHEMA_ARGS = {"schema": APP_DB_SCHEMA}


def fk(target: str):
    """Foreign key to <APP_DB_SCHEMA>.<target>, e.g. fk("users.id")."""
    return ForeignKey(f"{APP_DB_SCHEMA}.{target}", ondelete="CASCADE")


class User(Base):
    __tablename__ = "users"
    __table_args__ = SCHEMA_ARGS
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    tracks: Mapped[list["Track"]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (Index("ix_tracks_owner_id", "owner_id"), SCHEMA_ARGS)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(fk("users.id"))
    title: Mapped[str] = mapped_column(String(300))
    artist: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cover_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    lyrics: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    owner: Mapped[User] = relationship(back_populates="tracks")


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (
        Index("ix_import_jobs_owner_id", "owner_id"),
        Index("ix_import_jobs_status", "status"),
        SCHEMA_ARGS,
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(fk("users.id"))
    archive_name: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(30), default="queued")
    imported_count: Mapped[int] = mapped_column(Integer, default=0)
    error_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TrackEvent(Base):
    __tablename__ = "track_events"
    __table_args__ = (
        Index("ix_track_events_owner_id", "owner_id"),
        Index("ix_track_events_track_id", "track_id"),
        Index("ix_track_events_event_type", "event_type"),
        SCHEMA_ARGS,
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(fk("users.id"))
    track_id: Mapped[int] = mapped_column(fk("tracks.id"))
    event_type: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
