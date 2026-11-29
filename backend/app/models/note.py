"""notes —— 笔记真源(ADR 0003 §2.3)。doc 是 block JSON;markdown 列已删(0010)。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class Note(Base):
    __tablename__ = "notes"
    __table_args__ = (
        CheckConstraint("lang IS NULL OR lang IN ('zh','en','mixed')", name="notes_lang_chk"),
        CheckConstraint(
            "quality IS NULL OR quality IN ('core','normal','reference','junk')",
            name="notes_quality_chk",
        ),
        CheckConstraint("status IN ('active','archived')", name="notes_status_chk"),
        Index("notes_owner_status_idx", "owner_id", "status"),
        Index("notes_source_idx", "source_id"),
        # 纸篓部分索引(迁移 0019 用裸 SQL 建的,这里补声明):
        # archived_at 只对 status='archived' 的行有意义,部分索引让 30 天清理只扫归档行。
        # ⚠️ 迁移用 op.execute 建的索引不会进模型 → autogenerate 看不见它,
        #   下次生成迁移会「顺手」把它 drop 掉(2026-11-27 补齐)。
        Index(
            "notes_archived_at_idx",
            "archived_at",
            postgresql_where=text("status = 'archived'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(BigInteger, server_default="1", nullable=False)
    source_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sources.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    doc: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # markdown 列已于 0010 迁移删除(从未生成过的死列);API 的 markdown 字段由 doc 现场序列化
    lang: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'"), nullable=False
    )
    quality: Mapped[str | None] = mapped_column(Text)
    # AI 封面图的 media key(0023,封面批):竖版生图统一画风;NULL=未生成,书架走 CSS 假封面
    cover_key: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="'active'", nullable=False)
    # 纸篓时间戳(0019):status='archived' 时记录移入时刻,30 天自动彻底删的计时起点。
    # 只对 archived 行有值 —— 所有查询本来就已经过滤 status='active',软删后自动不可见。
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    source = relationship("Source", back_populates="notes")
    chunks = relationship("Chunk", back_populates="note", cascade="all, delete-orphan")
