from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, str_enum
from app.db.enums import WindowRequestStatus, WindowVoteStatus


class WindowVote(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A group vote to adopt or change the room's auto-confirmation review window (UC13/UC15)."""

    __tablename__ = "window_votes"
    __table_args__ = (
        CheckConstraint("source IN ('REP_INIT', 'CHANGE_REQUEST')", name="valid_source"),
        CheckConstraint("voting_period_minutes > 0", name="voting_period_positive"),
        CheckConstraint(
            "adopted_window_minutes IS NULL OR adopted_window_minutes > 0",
            name="adopted_window_positive",
        ),
        Index("ix_window_votes_room_id_status", "room_id", "status"),
        Index(
            "uq_window_votes_open_room",
            "room_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
        ),
    )

    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rooms.id", ondelete="CASCADE"))
    opened_by_member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("room_members.id", ondelete="RESTRICT")
    )
    source: Mapped[str] = mapped_column(String(20))
    voting_period_minutes: Mapped[int]
    status: Mapped[WindowVoteStatus] = mapped_column(
        str_enum(WindowVoteStatus),
        server_default=text("'OPEN'"),
        default=WindowVoteStatus.OPEN,
    )
    ends_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    adopted_window_minutes: Mapped[int | None]
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    reminder_sent: Mapped[bool] = mapped_column(server_default=false(), default=False)

    proposals: Mapped[list[WindowVoteProposal]] = relationship(
        back_populates="vote",
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    ballots: Mapped[list[WindowVoteBallot]] = relationship(
        back_populates="vote",
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class WindowVoteProposal(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A candidate auto-confirm window option inside a ``WindowVote``."""

    __tablename__ = "window_vote_proposals"
    __table_args__ = (
        UniqueConstraint("vote_id", "proposed_minutes"),
        CheckConstraint("proposed_minutes > 0", name="proposed_minutes_positive"),
    )

    vote_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("window_votes.id", ondelete="CASCADE"), index=True
    )
    proposed_minutes: Mapped[int]
    created_by_member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("room_members.id", ondelete="RESTRICT")
    )

    vote: Mapped[WindowVote] = relationship(back_populates="proposals", lazy="raise")


class WindowVoteBallot(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A member's approval vote on a ``WindowVoteProposal``."""

    __tablename__ = "window_vote_ballots"
    __table_args__ = (UniqueConstraint("proposal_id", "member_id"),)

    vote_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("window_votes.id", ondelete="CASCADE"), index=True
    )
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("window_vote_proposals.id", ondelete="CASCADE")
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("room_members.id", ondelete="RESTRICT")
    )

    vote: Mapped[WindowVote] = relationship(back_populates="ballots", lazy="raise")


class WindowChangeRequest(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A member request to open a vote to change an existing review window (UC15)."""

    __tablename__ = "window_change_requests"
    __table_args__ = (
        Index("ix_window_change_requests_room_id_status", "room_id", "status"),
        Index(
            "uq_window_change_requests_open_room",
            "room_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
        ),
    )

    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rooms.id", ondelete="CASCADE"))
    requested_by_member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("room_members.id", ondelete="RESTRICT")
    )
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[WindowRequestStatus] = mapped_column(
        str_enum(WindowRequestStatus),
        server_default=text("'OPEN'"),
        default=WindowRequestStatus.OPEN,
    )
    ends_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    message_id: Mapped[int | None] = mapped_column(BigInteger)

    agreements: Mapped[list[WindowChangeAgreement]] = relationship(
        back_populates="request",
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class WindowChangeAgreement(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A member's support agreement on a ``WindowChangeRequest``."""

    __tablename__ = "window_change_agreements"
    __table_args__ = (UniqueConstraint("request_id", "member_id"),)

    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("window_change_requests.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("room_members.id", ondelete="RESTRICT")
    )

    request: Mapped[WindowChangeRequest] = relationship(back_populates="agreements", lazy="raise")
