"""回填:存量笔记补 AI 封面(2026-11-29 封面批)。

走生产同一条写路径(generate_cover_for_note → store_media → notes.cover_key)。
幂等可续跑:已有 cover_key 的笔记直接跳过,中断后重跑从断点继续。
单张失败只记日志继续下一篇(封面是锦上添花,一篇失败不拦全库)。

跑法: cd backend && uv run python scripts/backfill_covers.py [--limit N] [--note ID]
看到什么算对: 末行 `回填完成:新增 N / 失败 M / 已有 K`;书架刷新后封面逐张出现。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

sys.path.insert(0, ".")

from dotenv import load_dotenv  # noqa: E402

load_dotenv("../.env")

from sqlalchemy import select  # noqa: E402

from app.core.db import session_factory  # noqa: E402
from app.models import Chunk, Note  # noqa: E402
from app.service.img.cover import generate_cover_for_note  # noqa: E402
from app.service.llm.resolve import resolve_img_config  # noqa: E402


async def _first_chunk_text(session, note_id: int) -> str:
    row = await session.execute(
        select(Chunk.text)
        .where(Chunk.note_id == note_id)
        .order_by(Chunk.ord)
        .limit(1)
    )
    return (row.scalar() or "")[:300]


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 篇(0=全部)")
    ap.add_argument("--note", type=int, default=0, help="只跑指定 note(调试用)")
    args = ap.parse_args()

    async with session_factory() as session:
        cfg = await resolve_img_config(session, 1)
        if cfg is None:
            print("❌ 生图三件套未配齐(设置页),回填直接退出")
            return
        stmt = (
            select(Note.id, Note.title)
            .where(Note.status == "active", Note.cover_key.is_(None))
            .order_by(Note.id)
        )
        if args.note:
            stmt = stmt.where(Note.id == args.note)
        todo = (await session.execute(stmt)).all()
        if args.limit:
            todo = todo[: args.limit]
        print(f"待回填 {len(todo)} 篇(生图 {cfg[2]},按张计费走你网关)")

        done = failed = 0
        t0 = time.time()
        for i, (note_id, title) in enumerate(todo, 1):
            excerpt = await _first_chunk_text(session, note_id)
            key = await generate_cover_for_note(
                note_id=note_id,
                title=title,
                excerpt=excerpt,
                session=session,
                owner_id=1,
            )
            if key:
                done += 1
                mark = "✅"
            else:
                failed += 1
                mark = "⚠️ (跳过,不影响其他)"
            print(f"  [{i}/{len(todo)}] {mark} note {note_id} {title[:24]} {time.time()-t0:.0f}s")
        print(f"回填完成:新增 {done} / 失败 {failed} / 其余已有封面")


asyncio.run(main())
