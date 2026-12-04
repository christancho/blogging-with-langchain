import uuid
from datetime import datetime
from sqlalchemy import DDL, ForeignKey, Index, String, Integer, Text, DateTime, Boolean, event, func, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from api.db import Base


class Site(Base):
    """A Ghost blog the writer can publish to. The Admin API key is stored encrypted."""

    __tablename__ = "sites"
    # At most one default site.
    __table_args__ = (
        Index("uq_sites_one_default", "is_default", unique=True, postgresql_where=text("is_default")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    ghost_api_url: Mapped[str] = mapped_column(Text, nullable=False)
    ghost_admin_key_enc: Mapped[str] = mapped_column(Text, nullable=False)
    ghost_author_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean(), nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean(), nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Job(Base):
    """Represents a blog generation job in the queue."""

    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Nullable only for jobs that predate any configured site.
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"), nullable=True, index=True)
    site: Mapped[Site | None] = relationship(lazy="selectin")
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    tone: Mapped[str] = mapped_column(Text, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_node: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    logs: Mapped[str | None] = mapped_column(Text, nullable=True)


# Postgres NOTIFY channel fired whenever the set of active jobs may have changed:
# a job is created or deleted, or its status / current_node changes. Log-only
# writes (the worker flushes Job.logs every 2s) deliberately do not fire it.
# GET /jobs/stream LISTENs here to push queue updates to the dashboard.
JOBS_CHANNEL = "jobs_changed"

# Production gets this from the alembic migration (d7e2a9c41f60); the listener
# below creates it for databases built with Base.metadata.create_all (tests).
JOBS_NOTIFY_FUNCTION_SQL = f"""
CREATE OR REPLACE FUNCTION notify_jobs_changed() RETURNS trigger AS $$
BEGIN
    PERFORM pg_notify('{JOBS_CHANNEL}', '');
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""
JOBS_NOTIFY_TRIGGER_SQL = """
CREATE TRIGGER jobs_changed_notify
AFTER INSERT OR DELETE OR UPDATE OF status, current_node ON jobs
FOR EACH ROW EXECUTE FUNCTION notify_jobs_changed()
"""

event.listen(Job.__table__, "after_create", DDL(JOBS_NOTIFY_FUNCTION_SQL).execute_if(dialect="postgresql"))
event.listen(Job.__table__, "after_create", DDL(JOBS_NOTIFY_TRIGGER_SQL).execute_if(dialect="postgresql"))


class Settings(Base):
    """Single-row application settings table."""

    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    default_tone: Mapped[str] = mapped_column(Text, nullable=False, default="informative and insightful")
    default_word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=3500)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    llm_model: Mapped[str] = mapped_column(Text, nullable=False, default="anthropic/claude-sonnet-5.5")
    # Partial per-node overrides of Config.NODE_LLM_DEFAULTS ({node: {effort?, temperature?}})
    llm_node_settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    auto_publish_to_ghost: Mapped[bool] = mapped_column(Boolean(), nullable=False, default=True)
