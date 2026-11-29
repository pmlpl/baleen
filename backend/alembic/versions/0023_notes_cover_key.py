"""notes.cover_key:AI 封面图的 media key(封面批,2026-11-29)。

背景:书架 71 篇笔记全是 CSS 假封面(id 取模 8 色书脊+纸面渐变)。生图模型的
正确分工与主人对齐后(知识图走 mermaid/svg,封面/氛围图才是它的用武之地),
所有来源(文件导入/视频转笔记/QA 存笔记)的笔记创建后异步生成统一画风竖版封面。

- 存 media key(64 位 hex,GET /api/media/{key} 公开取图),不存图片字节;
- NULL=未生成或生成失败,前端自然降级回现 CSS 假封面;
- 覆盖率=配齐生图三件套才生成(resolve_img_config 三项闸),失败永不影响导入。

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("notes", sa.Column("cover_key", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("notes", "cover_key")
