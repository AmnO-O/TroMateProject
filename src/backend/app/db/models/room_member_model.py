from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin, str_enum
from app.db.enums import MemberRole, MemberStatus

if TYPE_CHECKING:
    from app.db.models.room_model import Room
    from app.db.models.user_model import User


class RoomMember(UUIDPrimaryKeyMixin, Base):
    """Membership of a user in a room (``members`` in the SCRUM-117 ERD)."""

    __tablename__ = "room_members"
    __table_args__ = (
        UniqueConstraint("room_id", "user_id"),
        CheckConstraint(
            "debt_reminder_stage IN (0, 1, 2)",
            name="debt_reminder_stage_valid",
        ),
        # BR09: exactly one active Room Rep per room (at most one enforced here).
        Index(
            "uq_room_members_one_room_rep",
            "room_id",
            unique=True,
            postgresql_where=text("role = 'ROOM_REP' AND status = 'ACTIVE'"),
        ),
    )

    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rooms.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[MemberRole] = mapped_column(
        str_enum(MemberRole), server_default=text("'MEMBER'"), default=MemberRole.MEMBER
    )
    status: Mapped[MemberStatus] = mapped_column(
        str_enum(MemberStatus, length=32),
        server_default=text("'ACTIVE'"),
        default=MemberStatus.ACTIVE,
    )
    joined_at: Mapped[datetime] = mapped_column(server_default=func.now())
    left_at: Mapped[datetime | None]
    debt_since: Mapped[datetime | None]
    debt_reminder_stage: Mapped[int] = mapped_column(server_default=text("0"), default=0)

    room: Mapped[Room] = relationship(back_populates="members", lazy="raise")
    user: Mapped[User] = relationship(lazy="joined")
