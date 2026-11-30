"""projects 表 + qa_sessions.active_project_id:项目目录问答(ADR 0011,2026-11-30)。

背景:主人要用 baleen 学习一个项目(一边问一边让 AI 讲项目里的代码和文档)。现有
📎 附件只能上传单个文件,且 40000 字符处被 map-reduce 压成要点报告——目录结构、
文件边界、代码与文档的对应关系全丢,AI 只能在摘要上打转。

形态(主人拍板):项目列表在设置页管理,只存「名称 + 绝对路径」一条记录——不复制
文件、不入库正文(baleen 后端跑在本机,agent 的三个项目工具按路径直接读磁盘,项目
改了代码下一次问答读到的就是最新状态);问答页选用后**整段会话**带项目上下文,
不选 = 纯问答(现状,行为字节一致)。

- projects:(owner_id, root) 唯一,同一路径不许重复加两次;
- qa_sessions.active_project_id:FK ondelete SET NULL——项目被删会话不删,只是退回
  纯问答(对应 model 里的 ondelete="SET NULL")。

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0024"
down_revision: str | Sequence[str] | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("root", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "root", name="projects_owner_root_uq"),
    )
    op.create_index(
        "projects_owner_created_idx",
        "projects",
        ["owner_id", sa.text("created_at DESC")],
    )
    op.add_column(
        "qa_sessions",
        sa.Column(
            "active_project_id",
            sa.BigInteger(),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("qa_sessions", "active_project_id")
    op.drop_table("projects")