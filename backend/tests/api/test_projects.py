"""项目目录 API 测试(ADR 0011):清单增删 + 会话选用 + 删除级联退回纯问答。

关键不变量:**删掉一个项目,还在选着它的会话必须退回纯问答**(active_project_id
= NULL),不能留下悬空外键让下一次问答去读一个已删路径。
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from tests.api.test_qa import _headers_for  # noqa: F401 —— 复用多用户 token 工具


def _seed_session(env: SimpleNamespace, owner_id: int) -> int:
    """直插一条 qa_sessions(不起 LLM):返回 session id。

    走 env 的 factory(与 API 同一外层事务/savepoint),测试结束整体回滚,不污染开发库。
    """

    async def _insert() -> int:
        async with env.shared["factory"]() as session:
            result = await session.execute(
                text(
                    "INSERT INTO qa_sessions (owner_id, title) VALUES (:o, '项目测试') RETURNING id"
                ),
                {"o": owner_id},
            )
            sid = int(result.scalar_one())
            await session.commit()
            return sid

    return env.client.portal.call(_insert)


def _active_project(env: SimpleNamespace, session_id: int) -> int | None:
    async def _q() -> int | None:
        async with env.shared["factory"]() as session:
            return await session.scalar(
                text("SELECT active_project_id FROM qa_sessions WHERE id = :s"),
                {"s": session_id},
            )

    return env.client.portal.call(_q)


def test_create_list_delete_roundtrip(env: SimpleNamespace, tmp_path) -> None:
    """添加(路径归一化)→ 列表 → 删除;同一目录不许重复添加。"""
    root = str(tmp_path / "proj")
    (tmp_path / "proj").mkdir()  # 目录必须真在(后端按 os.path.isdir 校验)
    # 尾分隔符归一化用 os.sep:Windows 上 "\" 和 Linux 上 "/" 才会被 normpath 剥掉
    # (硬写 "\\" 在 Linux 是文件名的一部分,isdir=False=422——CI 抓到的跨平台假设)
    created = env.client.post("/api/projects", json={"name": "测试项目", "root": root + os.sep})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "测试项目"
    # 尾斜杠归一化:同一路径第二次添加必须被拒(唯一约束)
    dup = env.client.post("/api/projects", json={"name": "重复", "root": root})
    assert dup.status_code == 400

    listing = env.client.get("/api/projects")
    assert listing.status_code == 200
    assert any(p["id"] == body["id"] for p in listing.json())

    deleted = env.client.delete(f"/api/projects/{body['id']}")
    assert deleted.status_code == 204
    assert all(p["id"] != body["id"] for p in env.client.get("/api/projects").json())
    assert env.client.delete(f"/api/projects/{body['id']}").status_code == 404


def test_create_rejects_missing_directory(env: SimpleNamespace, tmp_path) -> None:
    """目录不存在 → 422 中文原因,不落库。只断「幽灵不在库里」,不断全库空——
    开发库里有主人的真实项目(2026-11-30 主人真的加了 learn-claude-code),
    「列表恰好为空」是靠巧合绿的(测试不许靠开发库恰好干净/恰好脏)。"""
    resp = env.client.post("/api/projects", json={"name": "幽灵", "root": str(tmp_path / "nope")})
    assert resp.status_code == 422
    assert "目录不存在" in resp.json()["detail"]
    names = [p["name"] for p in env.client.get("/api/projects").json()]
    assert "幽灵" not in names


def test_llm_content_cannot_carry_project_tree(env: SimpleNamespace, tmp_path) -> None:
    """llm_content 不变量(本批最容易被未来重构弄坏)。

    ``llm_content`` 由 ``build_qa_messages`` 产出并每轮重放;项目文件树只作为
    agent 的一条独立 system 注入,从不进 ``build_qa_messages`` 的 user 消息。
    一旦有人把项目树塞进 user 消息,一棵 15k token 的树会在 20 轮会话里被重放
    20 次——所以这里钉死:user 消息构造器**根本没有**项目入口。
    """
    from app.service.qa.agent import _PROJECT_TOOLS, AGENT_ADDENDUM
    from app.service.qa.answerer import build_qa_messages
    from app.service.qa.project_tools import build_project_index

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "g.md").write_text("hello\n", encoding="utf-8")

    messages, _meta = build_qa_messages("这个项目是做什么的", [])
    user_text = messages[-1]["content"]
    assert "【项目文件树】" not in user_text
    assert "项目文件树" not in user_text

    # 项目树确实能被构造出来(说明上面那句不是「因为压根造不出」而成立的假绿)
    tree = build_project_index(tmp_path)
    assert "docs/g.md" in tree
    # 且树、addendum、工具表三样都在 agent 侧,不在上面那份 user 消息里
    assert "项目" in AGENT_ADDENDUM
    assert {t["function"]["name"] for t in _PROJECT_TOOLS} == {
        "list_dir",
        "read_file",
        "grep_code",
    }


def test_set_session_project_and_clear(env: SimpleNamespace, tmp_path) -> None:
    """选用 → 返回该项目;传 null → 退回纯问答(库里 active_project_id = NULL)。"""
    sid = _seed_session(env, env.owner_id)
    created = env.client.post("/api/projects", json={"name": "P1", "root": str(tmp_path)})
    assert created.status_code == 201, created.text
    pid = created.json()["id"]

    headers = _headers_for(env, env.owner_id)
    resp = env.client.patch(
        f"/api/qa/sessions/{sid}/project", json={"project_id": pid}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == pid
    assert _active_project(env, sid) == pid

    cleared = env.client.patch(
        f"/api/qa/sessions/{sid}/project", json={"project_id": None}, headers=headers
    )
    assert cleared.status_code == 200
    assert cleared.json() is None
    assert _active_project(env, sid) is None


def test_delete_project_clears_session_selection(env: SimpleNamespace, tmp_path) -> None:
    """删项目 = 会话自动退回纯问答(不留悬空引用)。"""
    sid = _seed_session(env, env.owner_id)
    pid = env.client.post("/api/projects", json={"name": "P2", "root": str(tmp_path)}).json()["id"]
    headers = _headers_for(env, env.owner_id)
    env.client.patch(f"/api/qa/sessions/{sid}/project", json={"project_id": pid}, headers=headers)
    assert env.client.delete(f"/api/projects/{pid}").status_code == 204
    assert _active_project(env, sid) is None


def test_set_session_project_rejects_foreign_ids(env: SimpleNamespace, tmp_path) -> None:
    """会话不存在/项目不是本人的 → 404(不泄露存在性)。"""
    sid = _seed_session(env, env.owner_id)
    assert (
        env.client.patch("/api/qa/sessions/999999/project", json={"project_id": None}).status_code
        == 404
    )
    other_root = env.client.post(
        "/api/projects", json={"name": "别人的项目", "root": str(tmp_path)}
    ).json()["id"]
    resp: dict[str, Any] = env.client.patch(
        f"/api/qa/sessions/{sid}/project", json={"project_id": 999999}
    ).json()
    assert resp["detail"].startswith("会话或项目不存在")
    # 自己的项目仍然能选(上一行的 404 没有污染会话)
    ok = env.client.patch(f"/api/qa/sessions/{sid}/project", json={"project_id": other_root})
    assert ok.status_code == 200


def _prepare(payload, env, retrieve=None):
    """服务层直调 _prepare_chat_round:新会话无历史 → 不触发改写,零 LLM 调用。"""

    from app.api.qa import ChatRequest
    from app.service.llm import LLMClient
    from app.service.qa.chat import _prepare_chat_round

    async def fake_retrieve(query: str, *, top_k: int = 5, owner_id: int = 1, **_kw: Any):
        return SimpleNamespace(hits=[])

    async def _run():
        async with env.shared["factory"]() as db:
            rnd = await _prepare_chat_round(
                ChatRequest(**payload),
                retrieve=retrieve or fake_retrieve,
                llm=LLMClient(
                    base_url="https://api.example.test/v1",
                    api_key="sk-proj-SECRET",
                    model="fake-model",
                ),
                session=db,
                owner_id=env.owner_id,
            )
            await db.commit()
            return rnd

    return env.client.portal.call(_run)


def test_new_session_chat_carries_project_id(env: SimpleNamespace, tmp_path) -> None:
    """v49:新会话首问带 project_id → 会话创建即选上项目,首问就有项目上下文。"""
    pid = env.client.post("/api/projects", json={"name": "首问项目", "root": str(tmp_path)}).json()[
        "id"
    ]
    rnd = _prepare({"question": "这个项目是干什么的", "project_id": pid}, env)
    assert rnd.project_root == os.path.normpath(str(tmp_path))


def test_project_id_on_existing_session_is_ignored(env: SimpleNamespace, tmp_path) -> None:
    """已有会话传 project_id 忽略(切换只有一个入口:PATCH);别人的项目静默忽略(不炸首问)。"""
    a = env.client.post("/api/projects", json={"name": "A", "root": str(tmp_path)}).json()["id"]
    sid = _seed_session(env, env.owner_id)
    headers = _headers_for(env, env.owner_id)
    env.client.patch(f"/api/qa/sessions/{sid}/project", json={"project_id": a}, headers=headers)
    # 已有会话 + 无效 project_id:被忽略,项目仍是 A
    rnd = _prepare({"question": "继续问", "session_id": sid, "project_id": 999999}, env)
    assert rnd.project_root == os.path.normpath(str(tmp_path))
    # 新会话 + 别人的项目 id:静默忽略(纯问答)
    rnd2 = _prepare({"question": "新对话", "project_id": 999999}, env)
    assert rnd2.project_root is None


def test_session_detail_returns_active_project(env: SimpleNamespace, tmp_path) -> None:
    """GET /api/qa/sessions/{id} 回 active_project_id/name(v49):前端据此回显「📁」chip。"""
    pid = env.client.post("/api/projects", json={"name": "详情项目", "root": str(tmp_path)}).json()[
        "id"
    ]
    sid = _seed_session(env, env.owner_id)
    headers = _headers_for(env, env.owner_id)
    before = env.client.get(f"/api/qa/sessions/{sid}", headers=headers).json()
    assert before["active_project_id"] is None and before["active_project_name"] is None
    env.client.patch(f"/api/qa/sessions/{sid}/project", json={"project_id": pid}, headers=headers)
    after = env.client.get(f"/api/qa/sessions/{sid}", headers=headers).json()
    assert after["active_project_id"] == pid
    assert after["active_project_name"] == "详情项目"


def test_browse_root_lists_drives(env: SimpleNamespace) -> None:
    """browse 无参 = 盘符根(is_root=True,drives 是盘符列表;结构断言不绑具体盘符)。"""
    body = env.client.get("/api/projects/browse").json()
    assert body["is_root"] is True
    assert body["path"] == ""
    assert body["parent"] is None
    assert isinstance(body["drives"], list)


def test_browse_lists_subdirs_only(env: SimpleNamespace, tmp_path) -> None:
    """browse 一个目录:只列子目录(文件不列、$ 开头系统目录不列、符号链接不追)。"""
    (tmp_path / "sub_a").mkdir()
    (tmp_path / "sub_b").mkdir()
    (tmp_path / "$RECYCLE.BIN").mkdir()
    (tmp_path / "a_file.txt").write_text("not a dir", encoding="utf-8")
    body = env.client.get("/api/projects/browse", params={"path": str(tmp_path)}).json()
    assert body["is_root"] is False
    assert body["entries"] == ["sub_a", "sub_b"]
    # parent:tmp_path 的上一级(能往回走)
    assert body["parent"] == os.path.dirname(os.path.normpath(str(tmp_path)))


def test_browse_rejects_missing_dir(env: SimpleNamespace, tmp_path) -> None:
    resp = env.client.get("/api/projects/browse", params={"path": str(tmp_path / "nope")})
    assert resp.status_code == 422
    assert "目录不存在" in resp.json()["detail"]


def test_create_derives_name_from_folder(env: SimpleNamespace, tmp_path) -> None:
    """name 缺省 = 路径末段文件夹名(主人 2026-11-30 拍板:项目名就是文件夹名,不另填)。"""
    (tmp_path / "my_project").mkdir()
    created = env.client.post("/api/projects", json={"root": str(tmp_path / "my_project")})
    assert created.status_code == 201, created.text
    assert created.json()["name"] == "my_project"
    # 显式传 name 仍然生效(不强制覆盖)
    other = env.client.post("/api/projects", json={"name": "自定义名", "root": str(tmp_path)})
    assert other.status_code == 201
    assert other.json()["name"] == "自定义名"
