# eval 说明书（自己跑）

> 评测 = 出考卷 + 判卷 + 看分数。这里只有一件事要记：**一条命令规则**。

## 一条规则

所有脚本都在 `baleen\backend` 目录下用 `uv run` 跑（PowerShell）：

```powershell
cd D:\Perjects\智能笔记库\baleen\backend
uv run python ..\eval\scripts\<脚本名>
```

脚本路径已经锚定自身位置，从哪跑都不会断；不这样跑会退回系统 Python 报缺模块（脚本会给提示）。

## 目录四个，各一句话

| 目录 | 是什么 | 能不能删 |
|---|---|---|
| `inputs\` | 考卷原料：样本、金标准标注、候选池 | **不能**（金标准丢了要重标） |
| `queries\` | 题集：正式 `queries.csv` 19 行 = q01-q18 正例 + q20 内嵌负例（负例 CSV 另 24 行，总量 25）；**2026-12-15 修 q08/q18 陈旧标题标签 + 落地多答案口径（q06/q07/q09/q10/q13/q16/q17/q18 增补备选，note 列留依据）**；扩题候选 `queries_candidates_2026-12-15.csv` 94 条（覆盖 81/81 篇，**待复核未转正**）+ 复核单 `复核单_扩题_2026-12-15.md` | **不能**（人工标的期望；候选未经复核不得当正式题；`negative_form_snapshot.json` 是形态/哨兵基线快照，有 flag 别删，复核后用步 6 的 `--refresh-snapshot` 刷新） |
| `runs\` | 脚本产物（preds/报告快照/区间）+ **带日期的人工审计实录**（spike/复核/换装报告，2026-11-22 起惯例） | preds 与 report 快照**随便删**（跑一下就回来）；**带日期的审计实录不删**（不可再生，是决策取证） |
| `analysis\` | 结论：消融、缺陷台账 | 不删（论文引用） |

## 自己跑一遍（按序 1–11；5b 是 2026-12-15 新增的生产混合检索评测）

| 步 | 命令（接上面的 cd） | 出什么 | 看哪行 | 花钱 |
|---|---|---|---|---|
| 1 | `uv run python ..\eval\scripts\runner.py` | `runs\preds.csv`：35 行**占位**预测 | 终端 `[ok] 35 行` | 免费，秒级 |
| 2 | `uv run python scripts\g2_eval.py` | `runs\preds_live.csv`：35 行**真** G1/G2 判定 | 终端逐行判定 | **花 ~7 万 token** |
| 3 | `uv run python ..\eval\scripts\metrics.py` | `runs\report.md`：十节报告 | 文件头部加粗的**误拒率** | 免费 |
| 4 | `uv run python ..\eval\scripts\bootstrap.py` | 屏幕打印：每个数字带**区间** | 误拒率 `[下界, 上界]` | 免费 |
| 5 | `uv run python ..\eval\scripts\ablation.py` | **屏幕打印**（不写文件）：切块三档对比（现行多答案口径 300 档 R@5 94.4%/R@10 100%/MRR 0.789） | `[C]` 三档 R@5 表、`[E]` 逐条名次 | 免费，GPU 几分钟 |
| 5b | `uv run python ..\eval\scripts\retrieval_eval.py --json --report ..\eval\runs\retrieval_eval_2026-12-15_multigold.md` | 生产混合检索（pg_trgm+pgvector+RRF，与 `/api/search` 同链路）的 R@5/R@10/MRR@10/top1 + 逐条名次/耗时（现行多答案口径） | 终端汇总行；报告写指定路径 | 免费（本地模型），需 db 在跑；不需要 API 服务 |
| 5c | `uv run python ..\eval\scripts\check_query_candidates.py` → `uv run python ..\eval\scripts\retrieval_eval.py --queries ..\eval\queries\queries_candidates_2026-12-15.csv --candidate --report ..\eval\runs\retrieval_candidates_eval_2026-12-15.md` | 候选集（94 条/81 篇，**待主人复核·非正式成绩**）期望路径自检 + 生产混合检索基线（按主题/kind/未命中清单） | `[ok] ... 81/81`；候选报告顶部警示 | 免费（本地模型），需 db 在跑 |
| 6 | `uv run python ..\eval\scripts\negative_eval.py` | `runs\negative_report.md`：负例行为表（preflight v2 三段式+本地档） | PASS/FAIL（全 PASS=正常）；preflight 有 flag 先复核再跑 | 免费；`--refresh-snapshot` 复核虚惊后刷基线；`--live` 要后端+token |
| 7 | `uv run python ..\eval\scripts\review_agent.py` | `runs\ai_review.csv` + `runs\ai_agreement.md`：**AI 盲审 35 样本 + 一致率 + 分歧裁决单** | 一致率行 + 分歧裁决单（你只裁决分歧） | 花 LLM token（用你设置页配的模型；`--mode candidates` 盲审候选池，`--compare` 免费重算一致率） |
| 8 | `uv run python ..\eval\scripts\frame_eval.py` | 帧选择质量打分：无用帧混入率 / 有用帧召回率 / 零帧清单 | 三个汇总数字 + 逐条 PASS/FAIL；**FAIL 是题集抓到的真问题，不是脚本坏了** | 免费（只读库） |
| 9 | `uv run python ..\eval\scripts\quality_scan.py --stats --scan` | 终端：全库分层统计 + 启发式嫌疑（错字/废帧/口语残留） | `[scan]` 行的条数；明细在 `runs\quality_scan_<日期>.csv` | 免费（只读库） |
| 10 | `uv run python ..\eval\scripts\quality_scan.py --llm` | CSV 追加 LLM 终审判定（确认/否决启发式 + 新发现） | 逐篇 `typo= frame= style=` 行 | **花 token（全库每篇 ≤1 次调用，44 篇约 12 万 token）；`--resume` 断点续跑** |
| 11 | `uv run python ..\eval\scripts\quality_scan.py --report` | `runs\quality_scan_<日期>.md`：**分诊报告**（只列 flag + 量化指标 + 主人抽查包） | flag 清单 + 抽查包两节 | 免费 |

**命中口径（2026-12-15 修正 + 多答案扩展）**：`ablation.py` 与 `retrieval_eval.py` 共用
`_retrieval_common`——heading_path 必须相等，或实际是期望的更深子节；只有标题的祖先父块
（如整篇笔记根块）不能顶替具体小节。**多答案**：同一问题多篇笔记/多小节可答时，`expected_note_title`/
`expected_heading_path` 用 `||` 列全部备选，按路径面包屑根配对标题（避免标题×路径跨乘误判；同笔记
跨节 q11/q12 不变）。回归自测：`uv run python ..\eval\scripts\test_eval_paths.py`（14 条）。
`ablation.py` 的 `check_expected_paths` 与 `check_query_candidates.py` 也用同一口径，陈旧标签/缺失路径
会直接报错并给出库内相近路径。

**全库质检（2026-11-21 新增）**：AI 筛 100%、主人只看 flag 的分诊流程。步 9 免费可单独跑；步 10 是
成本闸（每篇 ≤1 次调用），步 11 把 CSV 汇成报告。启发式词典在脚本头 `DOMAIN_DICT`/`COMMON_WORDS`
（领域新词报了近似词误报 → 加进词典即可）。**只 flag 不修正**——主人裁决后另开修正批（PUT 修改留痕）。**v2 待办**（主人抽查实锤的维度缺口，
见脚本 docstring）：①图片内容冗余检查（alt 与所在章节正文重复，6095 §1.3 两截图实锤漏报）②代码段落
形态检测（JSON/HTTP 形态段落但无 codeBlock → 拍平嫌疑，161 §5.2 实锤=11-19 前旧 chunk 序列化存量，修复已在待重切块）。

**帧选择评测（backlog #6）的题集**在 `eval/queries/frame_selection_expectations.md`——主人 2026-11-19
对 7 条视频笔记的逐帧裁决（16 条期望）。⚠️ **存量笔记是旧筛选规则产物**，跑出来是「旧规则基线」；
要看新规则成绩必须先删旧笔记重导（防 dedupe）再跑。


**渲染回归探针（前端，不在上面 6 步里）**：
```
node scripts\probe_section_render.mjs
```
看到什么算对：最后一行 `全部通过`、退出码 0。覆盖 11-19 修的 6 个父块渲染分支
（围栏/无序/有序/引用/粗体/行内代码）+ 老笔记兼容 + XSS 底线，共 35 条断言。
**改 `frontend/src/utils/section.ts` 后必须跑这个**——否则渲染拍平类问题会静默回归。

**依赖关系**：步 3 吃步 1/2 的 preds；步 4 吃步 2 或 3；步 1、5、6、7 互相独立。
步 3 的报告默认用步 1 的占位 preds——**要看真成绩，用步 2 的**：
`uv run python ..\eval\scripts\metrics.py --preds ..\eval\runs\preds_live.csv`

## 该看到的数字（历史基线与 2026-12-15 现行值对照）

> **先看口径再引数字**：94.4% 是 **2026-10-31 / bge-large-zh-v1.5 / 15 篇语料 / 纯向量**的历史值；
> 2026-11-29 换装 Qwen3-Embedding-0.6B 后，现行语料是 81 篇。2026-12-15 已重跑纯向量与生产混合两路，
> **多答案口径**现行报告在 `runs/ablation_qwen3_81notes_2026-12-15_multigold.md` 与
> `runs/retrieval_eval_2026-12-15_multigold.md`；同日单答案口径旧报告
> `runs/ablation_qwen3_81notes_2026-12-15.md` / `runs/retrieval_eval_2026-12-15.md` 保留为历史口径。
> 候选题集基线（94 条/81 篇，**待复核·非正式**）在 `runs/retrieval_candidates_eval_2026-12-15.md`。

| 指标 | 基线值 | 出自哪步 |
|---|---|---|
| G2 误拒率（真跑，ok 口径） | **0/15 = 0%**（基线曾 53.3%） | 步 2+3 |
| 误拒率置信区间（ok 口径全量） | **0/47 = 0%，95% CI [0%, 7.5%]** | 步 4 |
| 误拒率置信区间（ok 口径 test 留出集） | 0/17 = 0%，95% CI [0%, 19.5%] | 步 4 |
| 检索 R@5（300 档，**2026-12-15 现行，纯向量，多答案口径**） | **94.4%（17/18）**，R@10 100.0%，MRR@10 0.789，top1 66.7% | 步 5 |
| 检索 R@5（**2026-12-15 现行，生产混合检索，多答案口径**） | **94.4%（17/18）**，R@10 100.0%，MRR@10 0.755，top1 66.7%，单条中位约 200ms | 步 5b |
| 检索 R@5（同 81 篇**单答案口径**，2026-12-15 多答案扩展前） | 纯向量 72.2%/94.4%/0.621/50.0%；生产混合 88.9%/94.4%/0.586/44.4%——**历史口径，与多答案不可混用** | 步 5/5b |
| 候选集基线（94 条/81 篇，**待主人复核·非正式成绩**） | 生产混合 R@5 **80.9%（76/94）**，R@10 96.8%（91/94），MRR@10 0.528，top1 30.9% | 步 5c |
| 检索 R@5（**历史 bge 15 篇纯向量，2026-10-31**） | 94.4%（17/18），CI [83%, 100%]——**历史口径，不可当现行生产指标** | 步 5 |
| 负例行为（25 条口径：CSV 24 + queries.csv 内嵌 q20） | preflight 三段全绿；本地档 gate 23 PASS / 2 WARN / 0 FAIL；live 判据「瞎引即 FAIL」 | 步 6 |
| 负例瞎引率（live，**2026-11-23 现行报告**，严格判据） | **0/25 FAIL**（agent 档；严格判据下 1 条会改判，b03/b06 等诚实归因留档人工抽查） | 步 6 `--live` |
| 负例瞎引率（**历史批，勿引为现行**） | 4/25，95% CI [4.5%, 36.1%]（Clopper-Pearson）——决策树时代 + 全批未联网根因 Tavily key HTTP 432；4 条定性见 `runs/negative_report.md` 之前的批次记录 | 步 6 `--live` |

数字和基线差一点别慌：真跑（步 2）是 LLM 判定，有微小波动是正常的；差很多才需要叫我。

> **关于误拒率「0%」怎么读（2026-11-19 修）**：47 条样本里 0 条误拒，**不等于**真实误拒率是 0。
> 正确说法是「0/47，95% 置信区间 [0%, 7.5%]」——真实值可能到 7.5%，只是样本太少没抓到。
> 脚本里比例类指标（误拒率/误丢率/话题召回/判定准确率/Recall@k）一律用 **Clopper-Pearson 精确区间**；
> 早先用百分位 bootstrap 会在零事件时报 `[0%, 0%]`（等于宣称「必然是 0」），那是错的，已修。

## 什么时候该重跑

- **改了导入闸门/检索/organizer 的代码** → 步 2+3+6（回归）
- **加了样本/改了标注** → 全跑
- **只是想看成绩** → 步 3（不动代码不花钱）
- **每批喂料后（~10 源落库）** → 步 9 + 步 6（负例 preflight v2 三段式：规则+形态+哨兵，分钟级零 LLM）——
  有 flag 先复核负例标签再喂下一批（q19 式静默腐坏就是这么防的）：顺带提及=确认后 `--refresh-snapshot` 更新基线；
  实质内容=改标签（missing→bait→false_premise 升级，q19→f01 是模板）或转正例。设计见 `runs\negative_queries_design_2026-11-23.md` §4。

## 不能删清单（防误删）

`inputs\` 全部（labels.csv 金标准 / samples 样本 / candidates 候选池）、`queries\` 全部、`analysis\` 全部、`scripts\` 全部、`TASK.md`、`rubric.md`。
`runs\` 里的一切都可以删——它们是脚本跑出来的，跑一下就回来。
