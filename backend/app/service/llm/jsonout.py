"""LLM JSON 输出的公共剥壳与解析(g2 闸与 organizer 共用,单一真源)。

LLM 爱把 JSON 裹进 markdown 围栏或前后缀说明文字里;这里统一剥壳 → 解析 →
顶层必须是 dict,失败抛 ValueError(调用方决定重试/降级)。报错文案是降级
留痕(review_runs.reasons / organizer.meta)的一部分,会原样进库,别随手改措辞。
"""

from __future__ import annotations

import json


def extract_json(text: str) -> str:
    """剥掉 markdown 代码围栏,并截取第一个 { 到最后一个 } 之间。"""
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    if not s.startswith("{"):
        start, end = s.find("{"), s.rfind("}")
        if start != -1 and end > start:
            s = s[start : end + 1]
    return s


def parse_json_object(content: str) -> dict:
    """extract_json → json.loads → 顶层必须是 dict;失败抛 ValueError。"""
    try:
        data = json.loads(extract_json(content))
    except json.JSONDecodeError as exc:
        raise ValueError(f"不是合法 JSON:{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("JSON 顶层不是对象")
    return data
