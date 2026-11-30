"""projects —— 用户本机的项目目录记录(2026-11-30,ADR 0011)。

只存「名称 + 绝对路径」一条记录:**不复制文件、不入库正文**。baleen 后端跑在用户
本机,agent 的三个项目工具(`app/service/qa/project_tools.py`)按路径直接读磁盘,
所以项目改了代码,下一次问答读到的就是最新状态。

多用户隔离同其他表:查询一律带 owner_id。root 的合法目录校验在 API 层
(`app/api/projects.py` 用 os.path.isdir),这里只存字符串——模型层不猜路径。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Project(Base):
    __tablename__ = "projects"
    # 同一用户同一路径不许加两次(设置页重复添加的唯一防护;大小写敏感的原始路径)
    __table_args__ = (
        UniqueConstraint("owner_id", "root", name="projects_owner_root_uq"),
        Index("projects_owner_created_idx", "owner_id", text("created_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(BigInteger, server_default="1", nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)  # 用户给项目起的名字
    root: Mapped[str] = mapped_column(Text, nullable=False)  # 本机绝对路径
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
