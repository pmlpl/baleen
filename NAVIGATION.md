# 导航

> 给主人用的文档入口，点击即跳。文档索引只此一处；各文档自身不重复列邻居。
> 路径均相对于仓库根 `baleen/`；`../日志/` 在仓库外（工作目录下）。

## 入口与状态

- [README](README.md) — 项目门面（技术栈 / 快速开始 / 给外部读者）
- [系统状态速览 STATUS](STATUS.md) — 模块表 / 测试基线 / 已知限制 / 未决（★ 迷路先读这个）
- [AGENTS](AGENTS.md) — AI 代理约定，开工必读
- [HANDOFF](HANDOFF.md) — 线间交接台（多 agent 协调）
- [黑话词典](docs/glossary.md) — 项目术语速查（G0/organizer/父块/基线/交付块……看不懂的词先查这里）

## 契约与决策

- [API 契约 v52](docs/api.md) — 前后端接口（版本以「变更记录」为准）
- ADR（技术决策，答辩素材）：
  - [0001 架构基线](docs/adr/0001-architecture-baseline.md)
  - [0002 解析栈](docs/adr/0002-parsing-stack.md)
  - [0003 数据模型](docs/adr/0003-data-model.md)
  - [0004 文本切分](docs/adr/0004-text-splitting.md)
  - [0005 导入摘要](docs/adr/0005-import-summary-and-artifacts.md)
  - [0006 图片视觉](docs/adr/0006-image-vision.md)
  - [0007 B 站字幕导入（已废弃 2026-12-07，字幕质量不可靠，视频统一走 0009）](docs/adr/0007-bilibili-subtitle-import.md)
  - [0008 G2 变编辑](docs/adr/0008-g2-judge-to-editor.md)
  - [0009 视频异步提取](docs/adr/0009-async-video-extraction.md)
  - [0010 问答链 agent 自主权边界](docs/adr/0010-qa-agent-harness.md)
  - [0011 项目目录问答](docs/adr/0011-project-directory-tools.md)
  - [0012 嵌入与转写模型换装](docs/adr/0012-embedding-asr-model-switch.md)
- [笔记格式规范](docs/note-format.md) — 完整笔记契约（格式层+内容层），人/AI 写笔记前必读；charter 由问卷生成存 DB，不再独立成文件
- [部署前的必检清单](docs/deployment-checklist.md) — 一旦要部署到任何非本机环境，B1/B2/B4/B6 等 descope 项全部自动重启，逐项过完才许上线

## 审查与提案（历史档案，不回改）

- [全库审查 2026-11-23](docs/review-2026-11-23.md) — A/B/C 三级问题清单 + 主人 descope 裁决（部署清单的来源）
- [全库审查 2026-11-26](docs/review-2026-11-26.md) — 复评：1 条撤回、1 条降级为 S3，教训「安全面推断必须读全函数上下文」
- 提案：[AI 结构图](docs/proposal-ai-diagrams.md) · [B 站 SESSDATA](docs/proposal-bilibili-sessdata.md)

## 交付历史

- 后端归档：[foundation](backend/delivery/2026-10-foundation.md) · [gates-retrieval](backend/delivery/2026-10-gates-retrieval.md) · [qa-and-eval](backend/delivery/2026-10-qa-and-eval.md) · [2026-11](backend/delivery/2026-11.md) · [2026-12](backend/delivery/2026-12.md)
- [评测线交付](eval/DELIVERY.md) · [前端线交付](frontend/DELIVERY.md)

## 评测（自己跑的说明书：[eval/README](eval/README.md)——一条规则 + 6 步 + 该看到的数字）

- 任务与规则：[TASK 任务书](eval/TASK.md) · [rubric 评分规则](eval/rubric.md) · [复核单](eval/queries/复核单.md)
- 跑批产物（`runs\` 可删可重跑，跑一下就回来）：preds / report / ci / negative_report——生成与看法见 [eval/README](eval/README.md)
- 消融：[ablation](eval/analysis/ablation.md) · [prefix_ablation](eval/analysis/prefix_ablation.md)
- 缺陷台账（模式归类 + A 档回归缺口）：[defects_ledger.md](eval/analysis/defects_ledger.md) · [defects_ledger.csv](eval/analysis/defects_ledger.csv)
- 负例题集：[negative_queries.csv](eval/queries/negative_queries.csv) · [q10 复核单](eval/queries/q10_复核单.md)

## 时间线（仓库外）

- [日志/](../日志/) — 按天开发日志 · [日志约定 README](../日志/README.md)

## 维护工具（脚本，非文档）

- `scripts/doc_lint.py` — 文档一致性检查（交付前必跑，0 ERROR）。15 项检查，其中**五条防漂移闸**（2026-11-29 加前四条，11-30 加第五条）：①活文档引用的文件/符号是否还存活、职责是否已搬走；②prompt 教模型的产品围栏是否都在 `docs/note-format.md` 登记；③活文档对码台账是否超期；④**改动耦合**——你改了某文件、某份契约文档正描述着它时就点名提醒（把「记得复核」变成「不做就报出来」）；⑤**数字副本**——基线/检查项数/自证条数/端点这类「当前值」写在哪都必须等于从代码算出的真源（同一份文件里两个数、glossary 停在旧值，这类漂移它专抓）
- `scripts/test_doc_lint_checks.py` — 上述五条闸的**自证测试**（**38 条**，口径=`pytest --collect-only`）（注入假漂移必须报红 + 干净状态必须报绿）。闸自己不测等于没通电；CI 与 pre-commit 都跑
- `scripts/doc_backfill.py` — 从 git log 生成待填交付块骨架
