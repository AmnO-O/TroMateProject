from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, str_enum
from app.db.enums import ScheduledJobStatus, ScheduledJobType


class ScheduledJob(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Durable background job for deadlines, reminders, and vote closures."""

    __tablename__ = "scheduled_jobs"
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_scheduled_jobs_status_run_at", "status", "run_at"),
        Index("ix_scheduled_jobs_job_type_target_id_status", "job_type", "target_id", "status"),
    )

    job_type: Mapped[ScheduledJobType] = mapped_column(str_enum(ScheduledJobType, length=40))
    status: Mapped[ScheduledJobStatus] = mapped_column(
        str_enum(ScheduledJobStatus),
        server_default=text("'PENDING'"),
        default=ScheduledJobStatus.PENDING,
    )
    room_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rooms.id", ondelete="CASCADE"), index=True
    )
    target_id: Mapped[uuid.UUID]
    run_at: Mapped[datetime]
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'")
    )
    attempts: Mapped[int] = mapped_column(server_default=text("0"), default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    locked_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
