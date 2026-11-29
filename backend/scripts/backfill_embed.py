"""回填:全库子块用当前 EMBEDDING_MODEL 重新嵌入(2026-11-29 换 Qwen3-Embedding-0.6B)。

走生产同一条写路径(embed_passage + EmbeddingsRepo.bulk_insert,主键 (chunk_id, model)
天然多模型共存——旧 bge 行留在库里不参与检索)。幂等:已有同 model 行的子块跳过。

跑法: cd backend && uv run python scripts/backfill_embed.py
看到什么算对: 最后一行 `回填完成:新增 N / 已有 M / 子块共 K`,DB embeddings 按 model 计数。
"""

from __future__ import annotations

import asyncio
import sys
import time

sys.path.insert(0, ".")

from dotenv import load_dotenv  # noqa: E402

load_dotenv("../.env")

from sqlalchemy import select  # noqa: E402

from app.core.db import session_factory  # noqa: E402
from app.models import Chunk as ChunkRow  # noqa: E402
from app.models import Note  # noqa: E402
from app.repo.repos import Repos  # noqa: E402
from app.service.embed import EMBEDDING_MODEL, embed_passage, load_seconds  # noqa: E402


async def main() -> None:
    t0 = time.time()
    async with session_factory() as session:
        repos = Repos(session, 1)
        rows = (
            await session.execute(
                select(ChunkRow.id, ChunkRow.text)
                .join(Note, Note.id == ChunkRow.note_id)
                .where(ChunkRow.is_parent.is_(False), Note.status == "active")
                .order_by(ChunkRow.id)
            )
        ).all()
        child_ids = [r.id for r in rows]
        existing = await repos.embeddings.existing_chunk_ids(child_ids, EMBEDDING_MODEL)
        todo = [(r.id, r.text) for r in rows if r.id not in existing]
        print(f"子块 {len(child_ids)},已嵌入({EMBEDDING_MODEL}) {len(existing)},待回填 {len(todo)}")

        if todo:
            vecs = embed_passage([t for _, t in todo], batch_size=64)
            rows_out = [
                (cid, EMBEDDING_MODEL, len(v), [float(x) for x in v])
                for (cid, _), v in zip(todo, vecs, strict=True)
            ]
            await repos.embeddings.bulk_insert(rows_out)
            await session.commit()
        print(f"模型加载 {load_seconds():.1f}s;嵌入+写库 {time.time() - t0:.0f}s")
        print(f"回填完成: 新增 {len(todo)} / 已有 {len(existing)} / 子块共 {len(child_ids)}")


if __name__ == "__main__":
    asyncio.run(main())
