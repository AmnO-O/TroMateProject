from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, text, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin


class OperatorAccount(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Dedicated back-office operator account with TOTP 2FA (UC14)."""

    __tablename__ = "operator_accounts"

    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    totp_secret: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(server_default=true(), default=True)
    last_login_at: Mapped[datetime | None]


class OperatorAuditLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Immutable audit log of operator actions (UC14, no PII)."""

    __tablename__ = "operator_audit_logs"
    __table_args__ = (Index("ix_operator_audit_logs_created_at", "created_at"),)

    operator_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("operator_accounts.id", ondelete="RESTRICT"), index=True
    )
    action: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'")
    )
