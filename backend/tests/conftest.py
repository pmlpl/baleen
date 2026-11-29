"""套件级护栏:测试一律关封面生图(2026-11-29 封面批)。

本地 dev 库 owner 1 在设置页配着**真实生图网关**,而管线测试直跑 run_import_async
会经过封面钩子——不关会在 pytest 里真烧钱。封面专属测试
(tests/service/img/test_cover.py)自行 monkeypatch 覆盖本桩(同一 monkeypatch
实例,后设覆盖先设)。
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _cover_generation_off(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _none(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr("app.service.img.cover.resolve_img_config", _none)
