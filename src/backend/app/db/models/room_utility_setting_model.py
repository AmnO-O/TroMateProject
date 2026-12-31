from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin, str_enum
from app.db.enums import UtilityType


class RoomUtilitySetting(UUIDPrimaryKeyMixin, Base):
    """Saved room-level utility tariff and last meter reading (UC04)."""

    __tablename__ = "room_utility_settings"
    __table_args__ = (
        UniqueConstraint("room_id", "utility_type"),
        CheckConstraint("unit_price IS NULL OR unit_price > 0", name="unit_price_positive"),
        CheckConstraint(
            "last_reading IS NULL OR last_reading >= 0",
            name="last_reading_non_negative",
        ),
    )

    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rooms.id", ondelete="CASCADE"))
    utility_type: Mapped[UtilityType] = mapped_column(str_enum(UtilityType))
    unit_price: Mapped[int | None] = mapped_column(BigInteger)
    last_reading: Mapped[int | None]
    last_billing_period: Mapped[str | None] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
