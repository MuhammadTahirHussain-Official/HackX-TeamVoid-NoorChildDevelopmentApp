"""Private conversations (D-06): only their author can read them, and they are deleted after 90 days."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id


class Conversation(Base):
    __tablename__ = "chat_conversations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("household_members.id", ondelete="CASCADE"), index=True
    )
    post_crisis: Mapped[bool] = mapped_column(default=False)
    retain_until: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ChatMessage(Base):
    """`enc_content` holds the text, the cards and the buttons. The open columns carry no private words."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "client_message_id"),
        CheckConstraint("role IN ('adult', 'assistant')", name="role"),
        CheckConstraint("llm_calls BETWEEN 0 AND 3", name="llm_calls"),
        Index("ix_chat_messages_order", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("chat_conversations.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(String(9))
    client_message_id: Mapped[uuid.UUID | None]
    reply_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"))
    enc_content: Mapped[bytes] = mapped_column(LargeBinary)
    language: Mapped[str] = mapped_column(String(8))
    intent: Mapped[str | None] = mapped_column(String(24))
    safety_outcome: Mapped[str | None] = mapped_column(String(20))
    llm_calls: Mapped[int] = mapped_column(SmallInteger, default=0)
    rating: Mapped[str | None] = mapped_column(String(4))
    created_at: Mapped[datetime]


class AiRun(Base):
    """Metadata of every model call: never a prompt, an answer or a person."""

    __tablename__ = "ai_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    purpose: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(24))
    model: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(40))
    data_class: Mapped[str] = mapped_column(String(16))
    latency_ms: Mapped[int]
    tokens_in: Mapped[int]
    tokens_out: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(index=True)
