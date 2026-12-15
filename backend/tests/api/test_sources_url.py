"""POST /api/sources/url 测试:视频链接导入(whisper/ASR 深度转写路)。

用 TestClient(in-process)+ fake enqueue(不连真 Redis),不下载任何媒体。
B 站 CC 字幕快速路 2026-12-07 废弃删除(ADR 0007),本文件只覆盖
whisper/ASR 异步导入与抖音。
"""

from __future__ import annotations

import pytest


def _post_url(env, url: str = "https://www.bilibili.com/video/BV1GJ411x7h7/"):
    return env.client.post("/api/sources/url", json={"url": url})


# ==================== whisper/ASR 异步导入测试 ====================


def test_whisper_import_async_returns_immediately(env) -> None:
    """视频导入:API 立即返回 201,不阻塞;enqueue_video_extract 被调用。"""
    resp = _post_url(env)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["deduped"] is False
    assert body["job_status"] == "queued"
    assert body["source_id"] > 0
    assert body["job_id"] > 0

    # enqueue_video_extract 被调了一次（不是 enqueue_import）
    assert len(env.video_calls) == 1
    call = env.video_calls[0]
    assert call["source_id"] == body["source_id"]
    assert call["owner_id"] == 1
    # enqueue_import 没被调（视频走 video 队列）
    assert env.calls == []


def test_whisper_import_creates_stub_source(env) -> None:
    """视频导入:创建占位 sha 的 stub source + video_extract job。"""
    resp = _post_url(env)
    body = resp.json()
    source_id = body["source_id"]

    async def check() -> None:
        async with env.shared["factory"]() as session:
            from app.repo import Repos

            repos = Repos(session, 1)
            source = await repos.sources.get(source_id)
            assert source is not None
            # 占位 sha（不更新为真实 sha）
            assert source.sha256.startswith("video:")
            assert "whisper" in source.sha256
            assert source.size_bytes == 0  # stub，还没提取
            assert source.parse_status == "pending"
            # parse_meta 有视频元信息
            meta = source.parse_meta
            assert meta["video_mode"] == "whisper"
            assert meta["video_url"] is not None
            assert meta["video_stage"] == "排队中"
            # job 的 kind 是 import（视频提取也是一种 import）
            job = await repos.jobs.get_by_dedupe_key(f"import:{source.sha256}")
            assert job is not None
            assert job.kind == "import"

    env.client.portal.call(check)


def test_whisper_import_dedupe(env) -> None:
    """同一 BVID 重复导入 → 同 source + job 复用
    （job 未完成→deduped=False 继续轮询）。"""
    first = _post_url(env)
    assert first.status_code == 201
    second = _post_url(env)
    assert second.status_code == 200
    body = second.json()
    assert body["deduped"] is False
    assert body["source_id"] == first.json()["source_id"]


def test_whisper_import_done_job_dedupes(env) -> None:
    """job 真完成过 → deduped=True,不再入队。"""
    first = _post_url(env)
    assert first.status_code == 201
    source_id = first.json()["source_id"]

    async def mark_done() -> None:
        async with env.shared["factory"]() as session:
            from app.repo import Repos

            repos = Repos(session, 1)
            source = await repos.sources.get(source_id)
            assert source is not None
            job = await repos.jobs.get_by_dedupe_key("import:" + source.sha256)
            assert job is not None
            await repos.jobs.update_status(job.id, "done")
            await session.commit()

    env.client.portal.call(mark_done)

    second = _post_url(env)
    assert second.status_code == 200
    body = second.json()
    assert body["deduped"] is True
    assert body["source_id"] == source_id
    assert len(env.video_calls) == 1  # done → 不重复入队


def test_whisper_import_failed_job_retries(env) -> None:
    """失败后重新导入 = 重试。deduped=False + job 重置 queued + 重新入队。

    这是用户反馈的真 bug:第一次因没配 cookies 失败,第二次被误报「之前导入过」。
    """
    first = _post_url(env)
    assert first.status_code == 201
    source_id = first.json()["source_id"]

    async def mark_failed() -> None:
        async with env.shared["factory"]() as session:
            from app.repo import Repos

            repos = Repos(session, 1)
            source = await repos.sources.get(source_id)
            assert source is not None
            job = await repos.jobs.get_by_dedupe_key("import:" + source.sha256)
            assert job is not None
            await repos.jobs.update_status(
                job.id, "failed", last_error="抖音拒绝访问（Cookies 无效或过期）"
            )
            await session.commit()

    env.client.portal.call(mark_failed)

    second = _post_url(env)
    assert second.status_code == 200
    body = second.json()
    assert body["deduped"] is False  # 重试不算去重
    assert body["source_id"] == source_id
    assert len(env.video_calls) == 2  # 重新入队了

    async def check_reset() -> None:
        async with env.shared["factory"]() as session:
            from app.repo import Repos

            repos = Repos(session, 1)
            source = await repos.sources.get(source_id)
            assert source is not None
            job = await repos.jobs.get_by_dedupe_key("import:" + source.sha256)
            assert job is not None
            assert job.status == "queued"
            assert job.last_error is None

    env.client.portal.call(check_reset)


def test_whisper_import_no_api_key_rejected(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """没配 API Key → 400（不入队）。"""
    from app.service.llm import resolve as resolve_module

    async def fake_resolve(session, owner_id):
        return ("http://fake/v1", "", "fake-model")

    monkeypatch.setattr(resolve_module, "resolve_llm_config", fake_resolve)
    resp = _post_url(env)
    assert resp.status_code == 400
    assert "API Key" in resp.json()["detail"]
    assert env.video_calls == []


def test_whisper_import_invalid_url(env) -> None:
    """非 B 站/抖音链接 → 400。"""
    resp = _post_url(env, url="https://www.youtube.com/watch?v=abc")
    assert resp.status_code == 400


def test_source_status_includes_video_stage(env) -> None:
    """GET /api/sources/{id} 返回 video_stage 字段。"""
    resp = _post_url(env)
    body = resp.json()
    status = env.client.get(f"/api/sources/{body['source_id']}")
    assert status.status_code == 200
    detail = status.json()
    assert "video_stage" in detail
    assert detail["video_stage"] == "排队中"
    # 白盒日志：初始有一条「排队中」
    assert "video_log" in detail
    assert isinstance(detail["video_log"], list)
    assert len(detail["video_log"]) == 1
    assert detail["video_log"][0]["stage"] == "排队中"
    assert detail["video_log"][0]["pct"] == 2


# ==================== 抖音视频测试 ====================


_DOUYIN_URL = "https://v.douyin.com/uqCjtoCtXh4/"


def test_douyin_whisper_import_async(env) -> None:
    """抖音视频导入:立即返回 201 + stub source（占位 sha video:douyin:*）。"""
    resp = _post_url(env, url=_DOUYIN_URL)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["deduped"] is False
    assert body["job_status"] == "queued"
    assert body["source_id"] > 0

    assert len(env.video_calls) == 1
    call = env.video_calls[0]
    assert call["source_id"] == body["source_id"]
    # 抖音不传 sessdata（B站 cookie），cookies 由 worker 从设置页读取
    assert call["sessdata"] == ""
    assert env.calls == []  # 不走 enqueue_import


def test_douyin_whisper_stub_source_sha(env) -> None:
    """抖音 stub source 的 sha256 是占位值 video:douyin:*。"""
    resp = _post_url(env, url=_DOUYIN_URL)
    body = resp.json()

    async def check() -> None:
        async with env.shared["factory"]() as session:
            from app.repo import Repos

            repos = Repos(session, 1)
            source = await repos.sources.get(body["source_id"])
            assert source is not None
            assert source.sha256.startswith("video:douyin:")
            assert source.size_bytes == 0
            assert source.parse_meta["video_mode"] == "whisper"
            assert source.parse_meta["video_stage"] == "排队中"

    env.client.portal.call(check)


def test_douyin_whisper_dedupe(env) -> None:
    """抖音:同一 URL 重复导入 → 同 source 复用（job 未完成→deduped=False）。"""
    first = _post_url(env, url=_DOUYIN_URL)
    assert first.status_code == 201
    second = _post_url(env, url=_DOUYIN_URL)
    assert second.status_code == 200
    body = second.json()
    assert body["deduped"] is False
    assert body["source_id"] == first.json()["source_id"]


def test_douyin_whisper_failed_job_retries(env) -> None:
    """抖音：失败后重新导入 = 重试（用户反馈的真 bug 场景）。"""
    first = _post_url(env, url=_DOUYIN_URL)
    assert first.status_code == 201
    source_id = first.json()["source_id"]

    async def mark_failed() -> None:
        async with env.shared["factory"]() as session:
            from app.repo import Repos

            repos = Repos(session, 1)
            source = await repos.sources.get(source_id)
            assert source is not None
            job = await repos.jobs.get_by_dedupe_key("import:" + source.sha256)
            assert job is not None
            await repos.jobs.update_status(job.id, "failed", last_error="抖音拒绝访问")
            await session.commit()

    env.client.portal.call(mark_failed)

    second = _post_url(env, url=_DOUYIN_URL)
    assert second.status_code == 200
    body = second.json()
    assert body["deduped"] is False
    assert len(env.video_calls) == 2  # 重新入队

    async def check_reset() -> None:
        async with env.shared["factory"]() as session:
            from app.repo import Repos

            repos = Repos(session, 1)
            source = await repos.sources.get(source_id)
            assert source is not None
            job = await repos.jobs.get_by_dedupe_key("import:" + source.sha256)
            assert job is not None
            assert job.status == "queued"

    env.client.portal.call(check_reset)


def test_douyin_full_url_whisper(env) -> None:
    """抖音完整 URL（www.douyin.com/video/{id}）也能导入。"""
    resp = _post_url(env, url="https://www.douyin.com/video/7467293802585378048")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["source_id"] > 0


# ==================== dedupe 假阳性回归（2026-11-19 复跑批次实锤） ====================


def test_whisper_reimport_after_note_delete_enqueues_again(env) -> None:
    """删笔记 → 重导同一视频 URL → 新 source 正常入队（不被旧 done job 静默跳过）。

    缺陷现场（2026-11-19 18:00 复跑批次）：DELETE /api/notes/{id} 在有孤儿 source 时
    连 source 行带 blob 一起删，但 ```jobs``` 行残留 status=done；重导时
    ``create_or_get_by_sha256`` 新建 source，``jobs.create_or_get`` 却按 dedupe_key
    命中旧 done 行 → API 返回 deduped=True、arq 队列空、新 source 永远卡「排队中」。
    """
    first = _post_url(env)
    assert first.status_code == 201
    source_id = first.json()["source_id"]
    job_id = first.json()["job_id"]
    assert len(env.video_calls) == 1

    async def finish_and_attach_note() -> int:
        from app.repo import Repos

        async with env.shared["factory"]() as session:
            repos = Repos(session, 1)
            job = await repos.jobs.get(job_id)
            assert job is not None
            await repos.jobs.update_status(job.id, "done")
            note = await repos.notes.create(
                source_id=source_id,
                title="dedupe 假阳性回归",
                doc={"type": "doc", "content": [{"type": "p", "text": "正文。"}]},
            )
            await session.commit()
            return note.id

    note_id = env.client.portal.call(finish_and_attach_note)

    # 删笔记 → v37 软删除:source 行**保留**(笔记进纸篓,可放回),不再级联删
    assert env.client.delete(f"/api/notes/{note_id}").status_code == 204

    async def no_active_note() -> bool:
        from sqlalchemy import func, select

        from app.models import Note

        async with env.shared["factory"]() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(Note)
                .where(Note.source_id == source_id, Note.status == "active")
            )
            return int(count or 0) == 0

    assert env.client.portal.call(no_active_note), "前置:软删后该 source 下不应再有 active 笔记"

    # 重导同一 URL:仍须重新入队,不许 dedupe 假阳性(否则新笔记永远不生成)
    second = _post_url(env)
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["deduped"] is False, "无可复用笔记时不许报『之前导入过』(哪怕 source 还在)"
    assert body["job_status"] == "queued"
    assert body["source_id"] == source_id, "软删不删 source,重导复用同一行"

    assert len(env.video_calls) == 2, "重导必须真的入队,否则新 source 永远卡「排队中」"
    assert env.video_calls[1]["source_id"] == body["source_id"]

    async def job_requeued() -> None:
        from app.repo import Repos

        async with env.shared["factory"]() as session:
            repos = Repos(session, 1)
            source = await repos.sources.get(body["source_id"])
            assert source is not None
            job = await repos.jobs.get_by_dedupe_key("import:" + source.sha256)
            assert job is not None
            assert job.id == job_id, "同 dedupe_key 复用同一 job 行(唯一约束),不新建"
            assert job.status == "queued", "旧 done 行必须被重置回 queued"

    env.client.portal.call(job_requeued)
