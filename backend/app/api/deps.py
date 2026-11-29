"""API 层共享依赖。

- ``SessionDep``:数据库会话
- ``CurrentUserDep`` / ``CurrentOwnerDep``:从 ``Authorization: Bearer <token>`` 解出当前用户
  及其 owner_id。多用户后**不再有 OWNER_ID 常量**,凡是要用户作用域的地方都用 CurrentOwnerDep。
- ``LLMClientDep``:LLM client 工厂(设置页 DB 配置优先,回退 .env,每请求现读 → 热生效)。
- ``body_size_guard(limit)``:请求体上限依赖工厂(各路由用自己的上限参数化)。
- ``/healthz`` 保持公开(前端健康探测不依赖登录)。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import session_factory
from app.models.user import User
from app.repo.user import UserRepo
from app.service.auth.token import TokenError, decode_token
from app.service.llm import LLMClient
from app.service.llm.resolve import resolve_llm_config

# auto_error=False:自己抛 401 并给中文 detail(默认实现抛 403 且文案不友好)
_bearer = HTTPBearer(auto_error=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """Bearer token → 当前用户;缺失/无效/过期/用户已不存在一律 401。"""
    if credentials is None or not credentials.credentials:
        raise _unauthorized("未登录")
    try:
        user_id, _username = decode_token(credentials.credentials)
    except TokenError as exc:
        raise _unauthorized(str(exc)) from exc
    user = await UserRepo(session).get_by_id(user_id)
    if user is None:
        raise _unauthorized("账号不存在")
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


async def get_current_owner(user: CurrentUserDep) -> int:
    """当前用户的 owner_id(业务表作用域都用它)。"""
    return user.id


CurrentOwnerDep = Annotated[int, Depends(get_current_owner)]


async def get_llm_client(session: SessionDep, owner_id: CurrentOwnerDep) -> LLMClient:
    """LLM client 工厂:设置页(DB 单行)优先,回退 .env;每次请求现读 → 热生效。

    测试用 ``dependency_overrides`` 换成带 FakeTransport 的假 client
    (qa/persona 引用的是同一个函数对象,override 一处两处都生效)。
    """
    base_url, api_key, model = await resolve_llm_config(session, owner_id)
    return LLMClient(base_url=base_url, api_key=api_key, model=model)


LLMClientDep = Annotated[LLMClient, Depends(get_llm_client)]


def body_size_guard(limit_bytes: int | Callable[[], int]):
    """请求体上限依赖工厂:只声明 Request,在解析 multipart 之前先挡一轮。

    各路由上限语义不同(上传 55MB / 附件解析 12MB),函数体收编进这里,上限由
    调用方绑定;调用方传 ``lambda: BODY_LIMIT_BYTES`` 让上限每请求现读模块常量
    ——测试 monkeypatch 模块常量才可达(直接传 int 会把值冻进闭包)。
    """

    async def guard(request: Request) -> None:
        limit = limit_bytes() if callable(limit_bytes) else limit_bytes
        raw = request.headers.get("content-length", "")
        if raw.isdigit() and int(raw) > limit:
            raise HTTPException(
                status_code=413,
                detail=f"请求体超过上限:{limit // (1024 * 1024)} MB",
            )

    return guard
