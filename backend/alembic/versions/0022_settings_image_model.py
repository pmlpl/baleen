"""app_settings 加生图模型三件套(img_base_url/img_api_key/img_model,2026-11-29)。

背景:主人要在设置页配生图模型(OpenAI 兼容 /v1/images/generations 协议),
问答与存笔记都能让 AI 生图。与 llm_* 三件套完全同构:base_url/model 为 NULL 时
回退 .env 的 IMG_*(非密钥);api_key NULL = 没配,生图功能整体关闭(按张计费,
没配齐就关,防止半配置误烧钱)——resolve_img_config 任一项缺失返回 None。

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("app_settings", sa.Column("img_base_url", sa.Text(), nullable=True))
    op.add_column("app_settings", sa.Column("img_api_key", sa.Text(), nullable=True))
    op.add_column("app_settings", sa.Column("img_model", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("app_settings", "img_model")
    op.drop_column("app_settings", "img_api_key")
    op.drop_column("app_settings", "img_base_url")
