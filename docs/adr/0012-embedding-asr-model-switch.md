# ADR 0012：嵌入与转写模型换装（Qwen3-Embedding-0.6B / Qwen3-ASR-0.6B）

- **日期**：2026-11-29（嵌入换装）/ 2026-11-30（转写换装）；2026-12-15 补记成 ADR
- **状态**：已采纳并已实现（嵌入换装 2026-11-29，转写换装 2026-11-30）
- **关联**：ADR 0001 决策 4 / 11、ADR 0003 §2.5 / §4.1、ADR 0004（切块纪律沿用）、ADR 0007（已废弃）、ADR 0009（视频异步提取）
- **落地位置**：`backend/app/service/embed/{__init__,embedder}.py`、`backend/app/service/asr_bridge.py`、`asr_worker.py`、`backend/app/core/config.py`、`backend/scripts/backfill_embed.py`、`setup.ps1`、`.env.example`

> 本 ADR 记录两次**换模型**决策：ADR 0001 决策 4 的 `bge-large-zh-v1.5` 与视频转写原用的 `faster-whisper-large-v3-turbo` 都已退役。
> 历史 ADR 正文保留当时论证，不回改；现状以本 ADR 与 `AGENTS.md` §4/§5 为准。

---

## 1. 背景

### 1.1 嵌入：bge-large-zh-v1.5 → Qwen3-Embedding-0.6B（2026-11-29）

主人导入全英文 README（笔记 12540《ComfyUI Workflows》）后，中文提问召不回它：
bge-large-zh-v1.5 中文专精但跨语言弱（中文 query 与英文 chunk 在向量空间里距离远）。
联网调研显示 Qwen3-Embedding 多语言基准强，但中文子集上 bge 系仍有优势——
因此没有直接照搬榜单，而是**用本项目自己的语料实测三模型后拍板**。

### 1.2 转写：faster-whisper turbo → Qwen3-ASR-0.6B（2026-11-30）

视频导入统一走 whisper/ASR 深度路后，转写质量与中文同音字/专名准确率成为笔记质量瓶颈。
2026-11-30 用 40 条 FLEURS 中文样本实测多候选模型后，主人拍板换装 Qwen3-ASR-0.6B，
当天接入生产（faster-whisper turbo 退役）。

---

## 2. 决策与实测依据

### 2.1 嵌入模型：技术选型 = 本地 `Qwen3-Embedding-0.6B`（1024 维，instruction-aware）

**证据出处**：`eval/runs/embed_model_switch_2026-11-29.md`（生成脚本 `eval/scripts/embed_compare.py`，
本地 GPU、零 API 成本；1752 子块 / 1099 父块；中文查询 19 条 + 跨语言查询 3 条）。

| 模型 | 中文 R@5 | 中文 R@10 | 中文 MRR@10 | 跨语言 R@5 | 嵌入耗时 |
|---|---|---|---|---|---|
| bge-large-zh-v1.5（换装前） | 52.6% | 63.2% | 0.284 | 33.3% | 52s |
| **Qwen3-Embedding-0.6B（采纳）** | **63.2%** | **78.9%** | **0.531** | **100.0%** | **25s** |
| bge-m3（淘汰） | 42.1% | 68.4% | 0.397 | 66.7% | 150s |

- 中文 R@5 52.6% → 63.2%、MRR@10 0.284 → 0.531、跨语言（中文问英文笔记）33.3% → 100%、耗时 52s → 25s；
  bge-m3 中文倒退且最慢，出局。
- **单模型换装，零架构改动**：`embeddings` 主键 `(chunk_id, model)` 天然支持多模型并存，检索按 `model` 过滤；
  `EMBEDDING_MODEL` 标签由 `EMBEDDING_MODEL_PATH` 目录名派生（`embed/__init__.py`），换模型 = 改路径 + 回填。
- **非对称检索机制随模型走**：`embed_query()` 指令感知——模型 `prompts` 有 `query`（Qwen3 系）走
  `prompt_name="query"`，否则退回 bge 系字符串前缀 `QUERY_PREFIX`；`embed_passage()` 永远裸文本；
  输出由模型自带 `Normalize` 做 L2 归一化，直接用内积。
- **切块纪律不动**：250–400 字 / `HARD_TOKEN_LIMIT=480` 沿用 ADR 0004 经消融校准的保守口径
  （`MODEL_MAX_TOKENS` 注释注明换装后真模型窗口 32K、512 只是保守护栏口径）；
  `count_tokens` 用当前加载模型的 tokenizer 实算。
- **生产验证**：回填 1752 子块 31s（`backend/scripts/backfill_embed.py`）；生产链路 ablation 300 档
  R@5 = 63.2% 与 spike 一致；活体中文问英文笔记《ComfyUI Workflows》TOP1 命中（188ms）。
- **清理与留存**（主人 2026-11-29 拍板「可以删掉，但要记得有过这方面的优化」）：删除 bge-zh/bge-m3
  权重（3.5GB）与库中 1452 行旧 bge 向量；优化历史固化进仓库——
  报告 `eval/runs/embed_model_switch_2026-11-29.md`、对比脚本 `eval/scripts/embed_compare.py`、
  回填脚本 `backend/scripts/backfill_embed.py`。
- 模型体量约 1.19 GB，权重放工作区根 `models/`（仓库外、永不进 git），路径由 `.env` 的
  `EMBEDDING_MODEL_PATH` 指定，代码不硬编码。

### 2.2 转写模型：技术选型 = 本地 `Qwen3-ASR-0.6B` + `Qwen3-ForcedAligner-0.6B`

**证据出处**：`eval/runs/asr_model_selection_2026-11-30/REPORT.md` 及同目录 `results/*.json`、
`scripts/*.py`、`samples/fleurs_zh_refs.json`；生产接入与端到端记录见
`backend/delivery/2026-11.md`（2026-11-30 换装块）与 `STATUS.md`。

- **测试口径**：FLEURS `cmn_hans_cn` test 前 40 条（428.9s，均长 10.7s），字符级 CER（去空白/去标点、
  中文数字归一后比对）。
- **结果**：Qwen3-ASR-0.6B 归 CER **5.12%** vs faster-whisper turbo **6.98%**（降 27%），
  逐条对 turbo **赢 14 / 输 1 / 平 25**；磁盘 1794MB vs 1546MB（+16%）。
  Qwen3-ASR-1.7B 归 CER 5.00% 但磁盘 4485MB、6GB 卡上载入后空闲显存 0MB、无法与常驻 embedding 共存，故不选。
  批量推理补测后 0.6B 达 40~41× 实时（batch=16~32），快于 turbo 24.5×，修正了初版「逐条只 4.24×」的误判。
- **架构：独立 venv + 子进程桥**。`qwen-asr` 钉死 `transformers==4.57.6`，与主 venv（5.21.0）冲突，
  且 5.21 加载该权重会**静默全 MISSING**；因此用独立 venv（`torch==2.14.1+cu126` + `qwen-asr`）+
  `asr_bridge.py` 子进程桥（每视频一次，退出释放显存，与常驻 embedding 1.2GB 错峰）+
  `asr_worker.py` CLI（结果走 UTF-8 文件不走 stdout，避开 Windows GBK）。
- **路径约束（2026-12 补充）**：`qwen-asr` 依赖的 nagisa/dynet C++ 层读不了含中文的安装路径，
  import 即崩；仓库在中文目录时 venv 必须放纯英文路径（如 `D:\venvs\baleen-asr`），
  通过 `.env` 的 `ASR_PYTHON` 指定——`setup.ps1` 会自动建该 venv 并写入 `ASR_PYTHON`
  （手动安装用 `--extra-index-url https://download.pytorch.org/whl/cu126`，不能覆盖 PyPI 主索引）。
  代码兜底默认 `backend/.venv-asr` 仅适用于仓库路径全英文的布局。
- **显存定档**：180s 粒度单批峰值 7103MB 必炸 → 定档 **30s 预切 × bs4 = 120s/批，共载 ForcedAligner
  峰值 4150MB、29.8× 实时**（降级档 bs2 3707MB 由子进程自动重试）；子进程内 GPU→CPU 降级梯。
- **时间戳**：生产 `{start,end,text}` 硬依赖 → 配 `Qwen3-ForcedAligner-0.6B`；
  `asr_worker.build_segments` 把逐字时间戳回映射成句段（标点保留，失配降级用词拼接绝不返回空）。
- **端到端实测**（抖音 Kubernetes 教学视频 1005s 重导）：转写 96s（≈10.5× 含加载）→
  LLM 校正 24/24 全中零漏（turbo 同视频 15 处；英文专名两引擎同病）→ 16 图按时间戳对章 →
  笔记 14546 落库（8 章 / 69 chunks / quality=core）。
- **清理**：turbo 权重（1.5G）已删；`faster-whisper` 包经主人确认从 `pyproject.toml` 移除（连带 ctranslate2）。
- **配置键**：`ASR_MODEL_DIR` / `ASR_ALIGNER_DIR` / `ASR_PYTHON`（模型目录默认从仓库根外 `models/` 派生；
  中文目录布局必须显式设 `ASR_PYTHON`）；2026-12-07 v52 另加 `ASR_MAX_DURATION_S`
  （正常导入轨默认 180 分钟，B 站风控 Playwright 兜底独立 60 分钟档不变）。

---

## 3. 被否决的备选方案

| 备选 | 否决理由（证据出处） |
|---|---|
| 嵌入维持 bge-large-zh-v1.5 | 跨语言召回差：中文问英文笔记 R@5 33.3%，换装后 100%（embed_model_switch 报告） |
| 嵌入换 bge-m3 | 本项目中文语料 R@5 42.1%，低于 bge-zh 的 52.6% 且耗时 150s（`embed_model_switch` 报告） |
| 查询先翻译成英文再检索 | 术语翻译风险 + 额外 token 成本；以多语言嵌入为主路（2026-11-29 调研结论，见交付块） |
| 转写维持 faster-whisper turbo | 归 CER 6.98% vs Qwen3-ASR-0.6B 5.12%，逐条输 1 赢 14（asr_model_selection REPORT） |
| 转写上 Qwen3-ASR-1.7B | CER 仅好 0.12pt，但磁盘/显存 4485MB，6GB 卡无法与 embedding 共存（REPORT §3） |
| 转写塞进主 venv | `qwen-asr` 与主 venv transformers 版本冲突，5.21 静默全 MISSING（交付块） |

---

## 4. 影响与已知限制

1. **换模型不是改配置就完事**：需改 `.env` 路径 + 重跑 `backend/scripts/backfill_embed.py` + 对比/ablation
   复确认（换模型 SOP 四步见 `backend/delivery/2026-11.md` 2026-11-29 块）；旧 bge 向量行已按主人决定清理。
2. **切块参数沿用旧模型期的保守口径**：250–400 字 / 480 token 未按 Qwen3 窗口放大（消融校准过，重切会作废校准）；
   Qwen3 的上下文窗口不在本文固化数字，以 `MODEL_MAX_TOKENS` 注释与代码常量为准。
3. **转写需独立 venv 且路径敏感**：仓库在中文目录时 venv 必须放纯英文路径并设 `ASR_PYTHON`；
   缺 venv/模型时文档导入不受影响，视频导入在转写阶段报错并给出创建指引。
4. **显存与时长**：6GB 卡上 embedding 常驻约 1.2GB + ASR 共载峰值 4150MB 贴上限（降级档 bs2 3707MB）；
   CPU 兜底约 1.5× 实时，长视频（如 4 小时）在 CPU 会逼近/超过子进程超时；正常轨默认上限 180 分钟，
   可用 `ASR_MAX_DURATION_S` 放大；B 站风控 Playwright 兜底维持 60 分钟。
5. **英文专名仍是弱项**：Qwen3-ASR 在中文同音字上优于 turbo，但英文专名两引擎同病，
   转写后的 LLM 自校正仍需保留（`parse_meta.llm_transcript_fix`）。
6. **证据可复现性**：候选模型权重已删除，但报告 + `results/*.json` + 脚本 + 样本清单归档在
   `eval/runs/` 下，可按报告步骤重下模型复跑。

---

## 5. 变更记录

| 日期 | 变更 |
|---|---|
| 2026-12-15 | 补记成 ADR：汇总 2026-11-29 嵌入换装与 2026-11-30 转写换装的决策、实测数字出处、影响与限制；历史 ADR 0001/0003/0004 加短注指向本文 |
