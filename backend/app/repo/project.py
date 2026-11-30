"""projects 的数据访问 + 会话选用的读写(ADR 0011)。

同 ``app/repo/settings.py`` 的约定:只 ``flush()`` 不 commit,事务边界由调用方定。
路径是否真的存在**不在这里判**——那是 API 层的职责(`app/api/projects.py` 用
``os.path.isdir`` 校验,给用户中文 422);repo 层只存字符串,不猜路径。
"""

from __future__ import annotations

from sqlalchemy import delete, select, update

from app.models.project import Project
from app.models.qa import QaSession
from app.repo.base import Repo


class ProjectRepo(Repo):
    async def list_projects(self) -> list[Project]:
        """按添加时间倒序(刚加的在顶上,设置页好找)。"""
        rows = await self.session.scalars(
            select(Project)
            .where(Project.owner_id == self.owner_id)
            .order_by(Project.created_at.desc(), Project.id.desc())
        )
        return list(rows)

    async def get(self, project_id: int) -> Project | None:
        return await self.session.scalar(
            select(Project).where(Project.owner_id == self.owner_id, Project.id == project_id)
        )

    async def find_by_root(self, root: str) -> Project | None:
        """同 owner 下同路径的项目(给 API 查重用:先查再插,不靠撞唯一约束报错)。"""
        return await self.session.scalar(
            select(Project).where(Project.owner_id == self.owner_id, Project.root == root)
        )

    async def add(self, *, name: str, root: str) -> Project:
        """新增一条项目记录。(owner_id, root) 唯一约束挡同一路径重复添加。"""
        row = Project(owner_id=self.owner_id, name=name, root=root)
        self.session.add(row)
        await self.session.flush()
        return row

    async def delete(self, project_id: int) -> bool:
        """删项目,并把还在选着它的所有会话退回纯问答(active_project_id = NULL)。

        模型里的 ondelete="SET NULL" 是数据库层兜底;这里显式 UPDATE 保证 ORM 事务内
        先清引用再删行,不依赖 DB 外键行为(测试库/迁移时序都不受影响)。
        """
        row = await self.get(project_id)
        if row is None:
            return False
        await self.session.execute(
            update(QaSession)
            .where(
                QaSession.owner_id == self.owner_id,
                QaSession.active_project_id == project_id,
            )
            .values(active_project_id=None)
        )
        await self.session.execute(delete(Project).where(Project.id == project_id))
        await self.session.flush()
        return True

    async def set_session_project(self, session_id: int, project_id: int | None) -> bool:
        """给会话选用/取消项目。会话或项目不是本人的 → False(调用方给 404)。

        ``project_id=None`` = 取消选用,回到纯问答(现状)。不改 ``updated_at``——
        「最近活跃」只认落消息(与重命名同口径),选项目不算活跃。
        """
        session_row = await self.session.scalar(
            select(QaSession).where(QaSession.owner_id == self.owner_id, QaSession.id == session_id)
        )
        if session_row is None:
            return False
        if project_id is not None and await self.get(project_id) is None:
            return False
        session_row.active_project_id = project_id
        await self.session.flush()
        return True

    async def get_active_project(self, session_id: int) -> Project | None:
        """会话当前选用的项目(未选用/项目已删 → None)。"""
        project_id = await self.session.scalar(
            select(QaSession.active_project_id).where(
                QaSession.owner_id == self.owner_id, QaSession.id == session_id
            )
        )
        if project_id is None:
            return None
        return await self.get(project_id)


__all__ = ["ProjectRepo"]
