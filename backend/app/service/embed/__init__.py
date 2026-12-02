"""向量化闸(AGENTS §5 决策4):文本 → 1024 维单位向量。非对称检索。"""

from pathlib import Path

from app.core.config import get_settings

from .embedder import (
    QUERY_PREFIX,
    count_tokens,
    embed_passage,
    embed_query,
    get_device,
    load_seconds,
)

# 落库到 embeddings.model 列的名字,取 EMBEDDING_MODEL_PATH 的目录名——单一真源:
# 换模型 = 改 .env 路径 + 回填(检索按 model 过滤,旧模型向量行留在库里不参与检索,
# 取证可查,不算污染;该表主键 (chunk_id, model) 天然支持多模型共存)。
EMBEDDING_MODEL = Path(get_settings().embedding_model_path or "").name or "Qwen3-Embedding-0.6B"

__all__ = [
    "EMBEDDING_MODEL",
    "QUERY_PREFIX",
    "count_tokens",
    "embed_passage",
    "embed_query",
    "get_device",
    "load_seconds",
]
