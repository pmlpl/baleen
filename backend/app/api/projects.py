"""项目目录 API:列表管理 + 会话选用(ADR 0011)。

只存「名称 + 绝对路径」一条记录——**不复制文件、不入库正文**。baleen 后端跑在
用户本机,agent 的项目工具按路径直接读磁盘,所以项目改了代码,下一次问答读到的
就是最新状态。路径合法性在这里校验(目录真在才算),repo 层只存字符串。

会话选用(`PATCH /api/qa/sessions/{id}/project`)与「重命名」同构:改的是**会话**
属性,选定即整段会话带项目上下文;不选 = 纯问答(现状,行为字节一致)。
"""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import CurrentOwnerDep, SessionDep
from app.models.project import Project
from app.repo.project import ProjectRepo

router = APIRouter(tags=["projects"])


class ProjectOut(BaseModel):
    id: int
    name: str
    root: str


class ProjectCreate(BaseModel):
    """name = 用户给项目起的名字;root = 本机绝对路径(必须是真存在的目录)。"""

    name: str = Field(min_length=1, max_length=80)
    root: str = Field(min_length=1, max_length=512)


class SessionProjectRequest(BaseModel):
    """会话选用哪个项目;``null`` = 取消选用(回到纯问答)。"""

    project_id: int | None = None


def _list_out(rows: list[Project]) -> list[ProjectOut]:
    return [ProjectOut(id=p.id, name=p.name, root=p.root) for p in rows]


@router.get("/api/projects", response_model=list[ProjectOut])
async def list_projects(session: SessionDep, owner_id: CurrentOwnerDep) -> list[ProjectOut]:
    return _list_out(await ProjectRepo(session, owner_id).list_projects())


@router.post("/api/projects", response_model=ProjectOut, status_code=201)
async def create_project(
    payload: ProjectCreate, session: SessionDep, owner_id: CurrentOwnerDep
) -> ProjectOut:
    """添加一个项目。路径必须指向本机真存在的目录,否则 422(中文原因)。"""
    name = payload.name.strip()
    root_raw = payload.root.strip()
    if not name:
        raise HTTPException(status_code=422, detail="项目名不能为空白")
    if not root_raw:
        raise HTTPException(status_code=422, detail="项目路径不能为空")
    # 归一化:去尾斜杠/反斜杠统一,同一路径不重复添加(唯一约束按归一化后的值判)
    root = os.path.normpath(root_raw)
    if not os.path.isdir(root):
        raise HTTPException(status_code=422, detail=f"目录不存在或不是目录:{root}")
    repo = ProjectRepo(session, owner_id)
    # 先查再插:同一路径已经加过就不许重复(唯一约束是兜底,这里给人话文案)
    if await repo.find_by_root(root) is not None:
        raise HTTPException(status_code=400, detail=f"这个项目已经添加过了:{root}")
    row = await repo.add(name=name, root=root)
    await session.commit()
    return ProjectOut(id=row.id, name=row.name, root=row.root)


@router.delete("/api/projects/{project_id}", status_code=204)
async def delete_project(project_id: int, session: SessionDep, owner_id: CurrentOwnerDep) -> None:
    """删项目;还在选着它的会话自动退回纯问答(active_project_id = NULL)。"""
    if not await ProjectRepo(session, owner_id).delete(project_id):
        raise HTTPException(status_code=404, detail=f"项目不存在:{project_id}")
    await session.commit()


@router.patch("/api/qa/sessions/{session_id}/project", response_model=ProjectOut | None)
async def set_session_project(
    session_id: int,
    payload: SessionProjectRequest,
    session: SessionDep,
    owner_id: CurrentOwnerDep,
) -> ProjectOut | None:
    """给会话选用/取消项目:选定后整段会话带项目上下文,AI 才注册三个项目工具。"""
    repo = ProjectRepo(session, owner_id)
    if not await repo.set_session_project(session_id, payload.project_id):
        # 会话不是本人的、或项目不是本人的 → 一律 404(不泄露存在性)
        raise HTTPException(status_code=404, detail=f"会话或项目不存在:{session_id}")
    await session.commit()
    project = await repo.get_active_project(session_id)
    if project is None:
        return None
    return ProjectOut(id=project.id, name=project.name, root=project.root)
