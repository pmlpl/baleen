# AGENTS.md — baleen 项目约定

> **任何 AI 编码代理（Trae / WorkBuddy / Claude Code / DSH / Cursor…）在动手前必须读完这份文件。**
> 这份文件是唯一的约定来源。里面写"已锁定"的东西，不要重新讨论、不要擅自替换。
>
> **本文件可被任何 agent 修改**（2026-11-07 主人授权，解除原「⛔ 只能由人类修改」限制）。
> 但每次改动必须：① 写进 §11 变更记录（日期 + 改了什么 + 为什么）；
> ② 在当次回复里说清改了哪条、为什么。**无痕改动视为破坏约定。**

---

## 1. 这是什么

**baleen** —— **个人**智能笔记库。

一句话定位：**一个能自己判断该不该收、收了之后还能被追问出处的本地知识库。**

- 交付背景：本科毕业设计（软件系统设计开发方向）
- 场景：**多用户（本地）**。用户名+密码+JWT，数据按 `owner_id` 隔离；不做计费/第三方登录
- 核心价值不在"存笔记"，在**准入判定**和**带出处的检索**

---

## 2. 目录职责

| 目录 | 内容 | 谁可以改 |
|---|---|---|
| `backend/` | Python / FastAPI 后端 | 后端任务 |
| `frontend/` | Vue 3 + TS 前端 | 前端任务 |
| `docs/` | 架构、API 契约、ADR | 文档任务 |
| `docs/adr/` | 技术决策记录（**答辩素材，边做边记**） | 文档任务 |
| `eval/` | 评测脚本、标注、报告 | 评测任务 |
| `eval/inputs/samples/` | **真实样本文件** | ❌ **任何人都不许动** |

**一句话边界**：一次任务只碰一个顶层目录；要跨目录，先说明为什么。

---

## 3. 硬约束（违反即返工）

1. **一次任务只碰一个顶层目录**（`backend/` / `frontend/` / `docs/` / `eval/` 之一）。
2. **不许擅自新增第三方依赖**。需要时先给出：用途、体积、维护状态、替代方案。等确认。
3. **不许创建或修改 `.env`**。只能改 `.env.example`。
4. **不许改 `eval/inputs/samples/` 下任何文件** —— 包括重命名、移动、修改内容。**文件名本身就是评测特征**，改了就等于毁掉样本。
5. **不许把任何密钥、token、密码写进代码或提交历史。**
6. 数据表结构变更**必须**带 Alembic migration，不许手改数据库。
7. 改完必须能跑通：`docker compose up -d` → 后端 `GET /healthz` 返回 200。
8. **不许推翻第 4、5 节已锁定的技术栈与架构**。要换，先写 `docs/adr/` 提案，等人确认。
9. **不许提前实现未列入范围的功能**（见第 8 节"明确不做"）。
10. Python 侧统一用 `uv` 管理依赖，不许混用 `pip install` / `requirements.txt`。
11. **改 `AGENTS.md` 必须留痕。** 允许 agent 修改本文件（主人 2026-11-07 授权），但每次改动都要：
    ① 在 §11 变更记录加一行（日期 + 改了什么 + 为什么）；
    ② 在当次回复里明示「改了哪条、为什么」。
    **借改本文件放宽自己的约束**（删硬约束、放开权限、跳过流程）等于破坏约定 —— 必须由主人在当次对话中明确授权才能做，且同样留痕。

---

## 4. 技术栈（已锁定）

### 后端
| 项 | 选定 | 备注 |
|---|---|---|
| 语言 | **Python 3.13.13** | 实测环境版本；若某库不兼容则降 3.12（`uv venv --python 3.12`） |
| 包管理 | **uv 0.12.2** | `uv sync` / `uv add` / `uv run` |
| 框架 | **FastAPI** + uvicorn | |
| ORM | **SQLAlchemy 2.x（async）** + **Alembic** | |
| 校验 | **Pydantic v2** | |
| 队列 | **arq** + Redis | 导入是长任务，**不许用 BackgroundTasks** |
| 数据库 | **PostgreSQL 17 + pgvector** | 业务 + 向量 + 全文 + JSONB 全在一个事务里 |
| 中文全文 | `pg_trgm` / `pg_bigm`（先 trgm） | 不用 zhparser（Windows 编译麻烦） |
| 对象存储 | 本地内容寻址目录 | `storage/{sha256[:2]}/{sha256}`，**blob 不许进数据库** |
| Embedding | **本地 `Qwen3-Embedding-0.6B`** | 2026-11-29 换装（原 bge-large-zh-v1.5 退役，见 ADR 0012）；1024 维；query 走 `embed_query()` 指令感知；见 §5 决策 4，路径在 §6 / `.env` 的 `EMBEDDING_MODEL_PATH` |
| 解析 | **pymupdf**(pdf) / **python-docx**(docx) / **markdown-it-py**(md) / **python-pptx**(pptx) / **`.txt` 纯文本直通** | 已定，见 `docs/adr/0002-parsing-stack.md`。`.txt` 编码探测 UTF-8→GB18030→`errors=replace`+warning。**`.doc` 不支持**——G0 明确报「请转成 .docx」；**扫描件与纯图片 → `no_text_expected`**（本来没文本层，该走 OCR，不是格式错误）；`.xlsx` 暂不支持 |
| 流式 | **SSE** | 不用 WebSocket |

### 前端
| 项 | 选定 |
|---|---|
| 框架 | **Vue 3 + TypeScript**（Composition API + `<script setup>`） |
| 构建 | **Vite** + **pnpm 11.22**（**不许用 npm**，Windows 长路径会炸） |
| 状态 | Pinia |
| 路由 | Vue Router |
| 编辑器（v2） | TipTap（ProseMirror 系，文档模型即 block JSON） |

### 基础设施
Docker 29.8.0 + Compose v5.5.1（`psql` 客户端未装，一律走容器）

---

## 5. 已定的架构决策（**不要重新讨论**）

> **完整论证见 `docs/adr/0001-architecture-baseline.md`**
> 那里有每一条的「代价」和「何时该推翻」，还有 **10 个被明确否决的备选方案**（答辩素材）。
> 下面只列结论，方便速查。

1. **PostgreSQL 单库**承载业务 + 向量 + 全文；**不引入独立向量库**
2. **笔记真源 = block JSON**（TipTap 兼容），markdown 只是渲染
3. **Embedding 用本地 `Qwen3-Embedding-0.6B`**（2026-11-29 由 bge-large-zh-v1.5 换装，见 ADR 0012）—— 硬后果见下方警告
4. **导入是确定性状态机**，不是 agent loop（必须可重放、可断点续跑）
5. **审核拆三道闸**：G0 解析 / G1 价值 / G2 归属 —— 便宜的先跑、早退
6. **G2 判「有没有可复用知识」**，不判「属于哪个学科」
7. **charter 是自然语言**；代码里**永远不许出现**领域枚举字段
8. **单用户 → 默认收 + 标质量**，不是默认拒（误拒代价 ≫ 误收代价）
9. **LLM 全走 OpenAI 兼容协议** + adapter + 能力标记
10. **embedding 记录 `model + dim`**，换模型 = 新建表重建，绝不原地覆盖
11. **业务表按 `owner_id` 隔离**（由 token 解出，曾写死 1）；查询只走 `Repo(owner_id)`
12. **数据模型的 6 张表**见 `docs/adr/0003-data-model.md`

### ⚠️ 决策 4 的硬后果（最容易踩的坑）

当前模型 **`Qwen3-Embedding-0.6B`**（1024 维；2026-11-29 从 `bge-large-zh-v1.5` 换装，见 ADR 0012）：

- **切块上限：250–400 汉字、`HARD_TOKEN_LIMIT = 480`**：沿用 bge 时期按 512 上限推导、并经消融校准的纪律（ADR 0004），换装后未改；token 数用当前模型 tokenizer 实算（`count_tokens`）。Qwen3 的上下文窗口本项目未固化实测数字，文档不写死。
- **小块检索 + 父块喂给 LLM**（small-to-big）是**必须**，不是可选优化。
- **非对称检索**：必须封成 `embed_query()` / `embed_passage()` 两个函数，**不许合成一个**。query 侧指令感知——模型 `prompts` 有 `query`（Qwen3 系）就走 `prompt_name="query"`，否则退回字符串前缀 `为这个句子生成表示以用于检索相关文章：`；passage 侧永远裸文本。
- 模型自带 `Normalize` 模块，输出**已 L2 归一化** → 直接用内积，别再归一化一遍。
- device 自动降级（`cuda if torch.cuda.is_available() else cpu`）——答辩机器可能没有 GPU。

> 沿革：换装前为 `bge-large-zh-v1.5`（`max_seq_length = 512`，vocab 21128 → **约 1 汉字 ≈ 1 token**，超 512 会被**静默截断**；query 加上述字符串前缀）。2026-11-29 三模型实测后换装 Qwen3-Embedding-0.6B，旧权重已删除，详见 `docs/adr/0012-embedding-asr-model-switch.md` 与 `eval/runs/embed_model_switch_2026-11-29.md`。

---

## 6. 环境事实（实测，别猜）

| 工具 | 版本 / 状态 |
|---|---|
| git | 2.56.0.windows.2 |
| Python | 3.13.13（`python` 与 `py` 均可用） |
| uv | 0.12.2 |
| Node | v24.15.0 |
| pnpm | **11.22.0**（用这个，不用 npm） |
| npm | 12.0.1 |
| Docker | 29.8.0 + Compose v5.5.1 ✅ |
| psql | ❌ 未安装 → 用 `docker compose exec db psql` |
| 系统 | Windows；shell 以 PowerShell 为主，路径用反斜杠 |

**嵌入模型本地路径**（2026-11-29 起为 `Qwen3-Embedding-0.6B`，**自包含**）

```
<本地路径，由 .env 的 EMBEDDING_MODEL_PATH 指定>
```

> 2026-11-29 三模型实测后由 `bge-large-zh-v1.5` 换装为 `Qwen3-Embedding-0.6B`（1024 维，约 1.19 GB；见 ADR 0012 与 `eval/runs/embed_model_switch_2026-11-29.md`）。`EMBEDDING_MODEL` 标签（落库到 `embeddings.model` 列）随 `EMBEDDING_MODEL_PATH` 目录名派生；换模型 = 改 `.env` 路径 + 用 `backend/scripts/backfill_embed.py` 回填，旧向量行按 model 过滤不参与检索。query 侧走 `embed_query()` 指令感知（模型自带 `query` prompt 用 `prompt_name`，否则退回字符串前缀）；passage 侧裸文本。
>
> ⚠️ **`models/` 在工作区根，不在 `baleen/` 仓库内** —— 权重永不进 git。
>
> 沿革：换装前为 bge-large-zh-v1.5（1.21 GB / 11 个文件，由 `asklaw` 的 HF 缓存快照展开符号链接后复制而来；实测 `max_seq_length=512`、输出 1024 维、1.5s 加载）；旧权重已按主人拍板删除。
>
> **路径写进 `.env` 的 `EMBEDDING_MODEL_PATH`，代码里不许硬编码。**

---

### 网络（很重要）

- **`github.com` 直连不通**（`schannel` 报错或超时）。
- 系统代理 `http://127.0.0.1:<代理端口>` 是**主人自己的代理工具，默认关闭**。
  要外网时先问主人是否已开启，**不要假设它可用**（2026-10-28 实测它处于关闭状态，设了反而全挂，见 `docs/adr/0002-parsing-stack.md` §3.4）。
- 让命令走通代理：

```powershell
$env:HTTP_PROXY='http://127.0.0.1:<代理端口>'
$env:HTTPS_PROXY='http://127.0.0.1:<代理端口>'
$env:NODE_USE_ENV_PROXY='1'   # Node 24 的 fetch 才认环境代理
```

- 因此：**依赖尽量走国内镜像**（pip 用清华源、npm 用 npmmirror、pnpm 配 registry）。

---

## 7. 常用命令

```powershell
# ---------- 依赖服务 ----------
docker compose up -d                 # postgres + redis
docker compose logs -f db            # 数据库容器日志(后端不在 compose 里,日志看 fastapi dev 控制台)
docker compose exec db psql -U baleen -d baleen   # 进数据库

# ---------- 后端 ----------
cd backend
uv sync                              # 装依赖
uv add <pkg>                         # 加依赖（先说明理由！）
uv run alembic upgrade head          # 迁移
uv run alembic check                 # 模型↔迁移一致性(有漂移即非零退出);改了模型就必须跑
uv run alembic revision --autogenerate -m "xxx"   # ⚠️ 生成后必须人工 review:迁移里用 op.execute 裸 SQL 建的索引,模型里没声明就看不见,会被 autogenerate 顺手 drop
uv run fastapi dev                   # 起开发服务

# ---------- 前端 ----------
cd frontend
pnpm install
pnpm dev
pnpm build

# ---------- 测试 ----------
cd backend                           # ⚠️ 必须:pyproject 是 pythonpath=["."],从仓库根跑 = No module named 'app'
uv run pytest -q                     # 全量(需 docker compose up -d)
docker compose exec db psql -U baleen -d postgres -c "CREATE DATABASE baleen_ci"   # 空库
DATABASE_URL="postgresql+asyncpg://baleen:baleen@localhost:5432/baleen_ci" \
  uv run alembic upgrade head        # 空库迁移到 head
DATABASE_URL="postgresql+asyncpg://baleen:baleen@localhost:5432/baleen_ci" \
  uv run pytest -q                   # ⚠️ 空库全量 = CI 同口径,见下

# ---------- lint（第五道门,与 CI 同口径） ----------
cd backend
uv run ruff check app tests          # lint(pre-commit 也挂了)
uv run ruff format --check app tests # format 检查;重排: uv run ruff format app tests
# organizer.py 的 E501 是登记过的单文件豁免(prompt 三引号内中文超宽,折行=改喂 LLM 的字节)

# ---------- 评测 ----------
python eval/scripts/candidates.py --samples eval/inputs/samples --out eval/inputs/candidates.csv
python eval/scripts/runner.py --samples eval/inputs/samples --out eval/runs/preds.csv --predictor fake
python eval/scripts/metrics.py --labels eval/inputs/labels.csv --preds eval/runs/preds.csv --split test
```

### 7.1 「空库同口径」必须跑（本地全绿 ≠ CI 绿）

开发库里有真实数据（owner 1 的 api_key、86 条自答记录、已推进的主键序列……），
测试跑在它上面会**偷偷吃到这些残留**——本地绿、CI 空库红，2026-11-27 首跑实锤：
36 个失败全在这类依赖上（35 个 api_key 前置闸 + 1 个 identity 序列 + 1 个自答总数）。

**规矩：动了 API/夹具/DB 相关测试的批次，交付前必须跑一次上面的「空库全量」，摘要行与本地全量一致才算过。**
夹具不许依赖开发库已有数据：需要什么自己造（假 key、造消息），造在事务内随夹具回滚。

---

## 8. 明确不做（别自己加戏）

| 不做 | 原因 |
|---|---|
| 邮箱验证 / 找回密码 / 第三方登录 | 只做用户名+密码；毕设评分不看更复杂的流程 |
| 多租户 / 计费 / 配额 / 管理后台 | 同上 |
| 自建向量库、自研 agent 框架 | 用现成的，省时间 |
| 实时协作、移动端、浏览器插件 | 超出范围 |
| 站内 WYSIWYG 编辑 | v2 再说；真源是 block JSON，随时能加 |
| Elasticsearch / Meilisearch | 中文召回不满意了再说 |
| 让 agent 自主决定导入流程的下一步 | 必须是确定性状态机 |

---

## 9. 代码规范

**Python**
- `ruff` 格式化 + lint，行宽 100
- 类型标注必须写（`mypy` 宽松模式）
- 分层：`api/`（路由）→ `service/`（业务）→ `repo/`（数据访问，**唯一允许发查询的地方**）
- 所有查询走 `Repo(owner_id)`，**不许裸用 session 拼 SQL**
- 禁止模块级可变全局状态（`current_user` 一律靠参数传）

**TypeScript / Vue**
- Composition API + `<script setup lang="ts">`，禁止 Options API
- `vue-tsc` 类型检查必须过
- API 调用统一走 `src/api/` 封装，组件里不许直接 `fetch`

**视图 script 行数闸（2026-11-26 主人拍板：上限 1000 行，语义 =「必须做决定」）**

- 每个 `frontend/src/views/*.vue` 的 `<script>` 段（含 `<script setup>`，多段累加）**不超过 1000 行**；
  `scripts/doc_lint.py` 机械检查（pre-commit 拦），超限即 ERROR。
- 超限时的处理**不是「必须拆」**，而是必须从下面选一条并留痕：
  1. **沿真实边界拆，且先测后拆**——拆前先给现有行为补 Playwright 探针当等价网
     （C1 / C2 / QaView 三次拆分都是这个模式），拆后探针跑绿再提交；
  2. **确认无自然边界 → 豁免登记**（下表），写清为什么拆不动。
     豁免 =「这个决定做过了」，不是「没人管」；
  3. **禁止为凑行数硬拆。**
- **反例（真实教训，别重复）**：QaView 的 SSE 发送循环只有 154 行，却读写父组件 **16 个状态**——
  照 props/emit 硬拆要 16 个 prop + 十几个 emit，比大文件更难读；它最后用 composable
  （共享 ref、不做管道）才拆成。**行数是信号，不是目标。**
- 豁免表（`doc_lint` 从本表读；行数已回落到阈值内必须删除该行，否则 WARN）：

| 豁免视图 | 登记时行数 | 登记日期 | 为什么拆不动 |
|---|---|---|---|
| （空） | — | — | — |

## §9.5 活文档对码（`doc_lint` 有三道闸盯着它）

**为什么要有这一节**：`doc_lint` 能机械判定「文件没了 / 符号搬走了 / 围栏没登记 / 基线不一致 / 同一个数写在多处不同值」，
但**判不了「文档描述了一句根本不存在的话」**——比如 note-format.md §7 曾描述一道「导入流水线在
rewrite 之后加格式校验」的环节，实际代码里从未实现。这类**语义漂移**由 AI 在交付时对码。

**关键认识**：这不是「等人工来查」。执行对码的就是 AI 自己——所以它必须被排进交付流程，
而不是指望谁记得。

### 触发时机（两条，机器负责把你领到文档面前）

| 闸 | 何时报 | 含义 |
|---|---|---|
| `check_doc_change_coupling` | **你改了某份契约文档引用到的代码文件** | WARN 会直接点名「某份 docs 文档引用了你刚改的那个文件」——此刻你脑子里还有上下文，顺手对一遍成本最低 |
| `check_doc_review_ledger` | 某份活文档**超 90 天**没对码 | 兜住「长期没人碰但已经漂了」的情况 |
| `check_numeric_copies` | **基线条数 / 检查项数 / 自证用例数 / 端点数写错了** | ERROR。这些「当前值」可能被抄在 STATUS/glossary/NAV 好几处，只要有一处不等于从代码算出的真源就报红；历史迁移写法（`796→**830**`）自动豁免 |

跑 `python scripts/doc_lint.py`，看到「改动耦合」WARN 就是**本次交付的必做项**，不是可看一眼的提示。

### 对码动作（不是「扫一眼」，是逐条验）

对 WARN 点名的每份文档，逐条过它的**行为断言**，每一句都问：

1. 这句话说的东西，在代码里**有落点**吗？（grep 得到吗）
2. 落点还在**它说的那个位置**吗？（还是搬走了 / 退居成离线脚本）
3. 有没有**反方向的遗漏**？（代码有、文档没说）

对不上的：**改文档**（标注「未实现 / 已退役 / 已迁至 X」），别留着当愿景。
改完把 §9.5 台账那行的日期更新成今天。

### 台账（`doc_lint` 从本表读；超 90 天即 WARN）

| 活文档 | 上次对码日期 | 备注 |
|---|---|---|
| `docs/note-format.md` | 2026-11-30 | **遗留已清**：§7「rewrite 后加格式校验」确认从未实现 → 改成现状表+不做二次校验的取舍说明；附录 §2 编号/H1H4H5 改标「主链路=organizer.renumber_headings_in_blocks / outline 仅回填脚本 / 主链路不判」；§3 已补 mindmap/html/img 与图片 src 三形态 |
| `docs/api.md` | 2026-12-15 | 对码核实：对 pipeline/organizer 的引用仅在变更记录区（历史事实不回改）；v27 的 video_log 三个埋点拆分后仍在。每批改端点必更；11-30 修时长上限措辞（90 分钟正常路径 / 60 分钟风控兜底）与 v48 基线段 829→830 衔接；12-02 收尾对码：41 端点逐条比对路由 + SSE 事件链/设置生图三件套/browse 行为抽查全一致（config.py 注释 bge→Qwen3 属措辞修正，不影响契约）；**12-07 v51 字幕路废弃**：`/sources/url` 删 `mode` 字段（whisper/ASR 成唯一视频导入路）+ 400/502/SESSDATA 段改写 + 契约 v50→v51；**12-07 v52 长视频上限**：正常导入轨 90→180 分钟（`ASR_MAX_DURATION_S` 可覆盖，主人 141 分钟教程）+ 400 段/≤90 分钟段改 180，契约 v51→v52；**12-15 收口对码**：修正 SESSDATA 段残留「字幕接口 player/v2」消费者（v51 已删）、400/502 段改为实际 HTTP 400/503 且超长/提取失败由 worker 写 `job.last_error`/`video_stage` 经 `GET /sources/{id}` 呈现、占位 sha 补抖音格式、303/423 行 bge 措辞→当前 Qwen3-Embedding-0.6B / 历史测量口径注 |
| `docs/glossary.md` | 2026-12-15 | 对码核实：`_VIDEO_KEEP_EXTRA` 仍为 pipeline 模块级；g1/组织者/charter 三条与代码一致。历史：对码曾抓出 organizer 声称读 charter（实测 0 引用）、doc_lint 声称 6 项检查（实际 14 项），已修；11-30 修基线词条 775→837；12-02 收尾对码：15 项检查/837 基线/五闸描述由数字副本闸机核一致；**12-07 基线词条 837→804**（v51 字幕路废弃批，「只增不降」补功能删除例外注）；**12-15 收口对码**：SESSDATA 词条补 yt-dlp cookie + 风控 Playwright 兜底、去掉「只在 412 时」过窄断言并标注 CC 字幕接口已废弃；doc_lint 15 项检查/五闸、基线 804 与数字副本闸一致 |
| `AGENTS.md` | 2026-12-15 | 对码：§4 Embedding 行、§5 决策 3 与硬后果/§6 模型路径段由已退役 `bge-large-zh-v1.5` 改为现行 `Qwen3-Embedding-0.6B`（2026-11-29 换装，1024 维，query 走 `embed_query` 指令感知，路径由 `.env` 的 `EMBEDDING_MODEL_PATH` 指定；未证实数字不补写），历史 bge 规则降为沿革注；补 ADR 0012 引用 |
| `STATUS.md` | 2026-12-15 | 每批必更；本轮对码修「测试基线」代码块 796→837（加粗声明早已 837，代码块漏同步）；**12-07 v51 批**：基线声明/代码块/ci.yml 三处 837→804 同步 + 字幕导入模块行改已废弃；**12-15 收口批**：最后更新更 2026-12-15 + 速览摘要补本批，基线 804 不变 |
| `NAVIGATION.md` | 2026-12-15 | 对码修正：自证测试数 25→31→**38**（口径 pytest --collect-only，12-02 收尾对码复跑 38 passed 确认）；**12-07 v51 批**：ADR 0007 条目标「已废弃 2026-12-07」；**12-15 收口对码**：API 契约条目 v50→v52、ADR 列表补 0012、交付归档补 2026-12；doc_lint 15 项检查/自证 38 条复核一致 |
| `README.md` | 2026-12-15 | 对码修正：输出格式补 ```mindmap（原按库名写 markmap 易误解围栏名）与 ```img 生图；**12-15**：视频导入前置改为与 `setup.ps1` 实际行为一致（推荐跑 setup.ps1；独立 ASR venv 放纯英文路径如 `D:\venvs\baleen-asr`、安装用 `--extra-index-url`、把 `ASR_PYTHON` 写入 `.env`），技术栈表同步校准 |
| `docs/deployment-checklist.md` | 2026-12-02 | 未公网部署，平时不对码；11-30 修四处行号漂移（B4 config.py:61→69、B2 library.py:447→449、S2 upload.py:63→62、S3 video_extractor.py:682→777）；12-02 收尾对码逐处打开复核仍准 |
| `HANDOFF.md` | 2026-11-29 | 线间交接台，随用随更 |

**提交信息**（Conventional Commits）

```
feat(backend): 加 G1 价值闸的启发式打分
fix(frontend): 修上传进度条在失败时不回零
docs(adr): 记录为什么不用 MongoDB
eval: 补 10 条测试文档类样本
chore: 升级 uv 到 0.13
```

---

## 10. 给 AI agent 的开工流程

**每次新会话，照这个顺序：**

1. 读 `AGENTS.md`（本文件）→ 读 `STATUS.md`「当前状态速览」+ `NAVIGATION.md`（架构地图；`docs/architecture.md` **不存在，别去找**——架构说明以 NAVIGATION + `docs/adr/` 为准）
2. 明确你要动的是哪个顶层目录，说出来
3. 列出你打算创建/修改的文件清单 → **等人确认**
4. 动手，只碰清单里的文件
5. 自测：命令能跑通、类型检查过、没碰 `eval/inputs/samples/`
6. **文档同步（交付的一部分，不是可选项）**
   - 写交付块：`backend/delivery/<阶段>.md` · `frontend/DELIVERY.md` · `eval/DELIVERY.md`（格式见 `HANDOFF.md` §4）
   - 有实质工作就写当天日志：`../日志/YYYY-MM-DD.md`（规范见其 `README.md`）
   - 改了接口 → `docs/api.md` 升版本号 + 写变更记录
   - 跑 `python scripts/doc_lint.py`，**ERROR 必须为 0**（pre-commit 已挂这个闸）
   - **看「改动耦合」WARN**：它点名的文档就是你刚改的代码所描述的契约 → 按 §9.5「对码动作」逐条核对文档里的行为断言，对不上就改文档，然后更新台账日期。**语义漂移机器判不了，这是 AI 自己的活，不是可选项。**
7. 交付时说明：改了什么、为什么、怎么验证的、还有哪些已知限制

> **没写文档的交付不算交付。** 代码进仓库但交付块/日志缺一条，
> 下一个人就得从 `git log` 里考古——这正是 2026-11 上旬发生过的事。

**评测任务**另有专门的任务书：`eval/TASK.md`（含分阶段要求，**不要一次做到尾**）。

---

## 11. 变更记录

| 日期 | 变更 |
|---|---|
| 2026-08 | 初版：技术栈与架构决策落定，评测脚手架启动 |
| 2026-08 | 加硬约束 11：禁止 AI 修改本文件（防止 agent 自我扩权） |
| 2026-08 | 修正 §6 模型目录说明：原「删 pytorch_model.bin 可省 1.2G」是错的，会毁掉 79e7739b 快照；并补充"权重永不进 git" |
| 2026-10-28 | 解析栈定稿（ADR 0002）：pymupdf / python-docx / markdown-it-py / python-pptx；`.doc` 不支持；§6 代理条目改为"主人自己的工具、默认关闭" |
| 2026-10-28 | 解析栈补充：`.txt` 支持（编码探测 UTF-8→GB18030）；纯图片归 `no_text_expected` 而非 unsupported；扫描件判定改用最大页字符数 |
| 2026-10-28 | 补 ADR 0001（架构基线）+ ADR 0003（数据模型）；§5 改为速查结论，论证移入 ADR 0001 避免重复 |
| 2026-10-28 | 模型自包含：bge 从 `asklaw` 搬到 `智能笔记库\models\bge-large-zh-v1.5`（展开符号链接，1.21 GB）；§6 路径与说明同步更新 |
| 2026-11-07 | **解除「禁止 AI 修改本文件」**（主人明确授权）：§3.11 改为「改必须留痕」（§11 记录 + 回复明示），头部声明同步；理由——原限制挡住的是「有痕改动」，挡不住真实漂移，而漂移只能靠改约定来治 |
| 2026-11-07 | §10 开工流程把「文档同步」列为第 6 步（原来只在第 6 步「交付说明」里含糊带过）：交付块 / 当天日志 / api.md 版本 / `doc_lint` 0 ERROR；并明确「没写文档的交付不算交付」 |
| 2026-11-26 | §9 新增「视图 script 行数闸」（**主人拍板**，WorkBuddy 复评报告 §3 P0.2 落地）：视图 `<script>` 上限 **1000 行**，`doc_lint` 机械拦；语义是「**必须做决定**」而非「必须拆」——超限时二选一：①沿真实边界**先测后拆**（补 Playwright 等价网再动），②确认无自然边界则**豁免登记**（表在 §9，须写清理由）；**禁止为凑行数硬拆**。理由：QaView 两周内「拆到 1890 → 又长回 2482 → 再拆到 832」的循环证明没有闸的约定拦不住增长；send() 读写 16 个父状态的教训证明硬拆会造出更脆的架构。阈值取 1000（非提案的 800）是主人裁决——豁免机制存在后数字只是提前量，不必让闸上线第一天就逼拆 |
| 2026-11-09 | charter.md 退役 + 笔记契约内容层：① 删 `charter.md`（charter 已问卷化存 DB，不再手写文件）；② `config.py` `DEFAULT_CHARTER` 改通用兜底（去掉"软件本科生"身份预设）；③ `docs/note-format.md` 加 §5 内容层（5 条好笔记骨架：用自己的话/原子化/定义+例子/三段可复现/出处，融合 charter 判据 + Zettelkasten）；④ `generator.py` prompt「判据」「笔记长什么样」对齐内容层；⑤ `g2.py` warning 文案 `charter.md`→章程；⑥ `api.md` v18→v19 + 优先级描述更新；⑦ NAVIGATION/HANDOFF/各 docstring 同步清理 `charter.md` 引用。跨 docs/backend/frontend/根目录，理由：charter.md 退役的引用散落全项目 |
| 2026-11-12 | §1 定位去掉「中文优先」（主人拍板：定位就是「智能笔记库」）：同步 `docs/adr/0001` §1、`backend/pyproject.toml` description、`eval/TASK.md` §一。跨根目录/docs/backend/eval，理由：同一句定位散落 4 处；测试 fixture `utf8.txt` 中的「中文优先」是 UTF-8 编码测试文本，与定位无关，不动 |
| 2026-11-18 | eval/ 目录按职责重组（inputs 标注语料 / queries 题集 / runs 跑批产物 / analysis 分析 / scripts 脚本，顶层 27→9 条目）：samples/candidates/labels/split_meta 迁入 inputs/，report/ci/preds 迁入 runs/，消融与缺陷台账迁入 analysis/；§3/§6/§10 的 eval 路径同步；eval_capture.py 归档路径随迁（532 passed，doc_lint 0/0） |

| 2026-11-27 | §7 新增「测试」命令块 + §7.1「空库同口径必须跑」：CI 首次实跑红了 36 个测试，根因**全是对开发库残留数据的隐式依赖**（35 个靠 owner 1 已有的真 api_key 过上传/视频导入的 key 前置闸、1 个靠 identity 序列已被真实数据推进过、1 个靠开发库那 86 条自答记录），空库上全暴露；夹具改为自带数据（假 key + 自造消息，事务内回滚），并补 `setval` 修正手插 id=1 的序列。理由：本地开发库有真数据 → 本地永远绿，只有空库能复现 CI；这类缺陷不会自己消失。同时 §7 原本**没有** pytest 命令（ci.yml 注释声称「与 AGENTS §7 同口径」是假的），一并补齐 |
| 2026-11-27 | §7 补 `uv run alembic check` 命令 + `alembic revision --autogenerate` 的裸 SQL 索引警告：审计发现两处**模型↔迁移漂移**（`jobs_dedupe_uq` 模型停在 0008 之前的老定义、迁移 0019 裸 SQL 建的 `notes_archived_at_idx` 没在模型里声明），autogenerate 下一条迁移会把它们**静默改回去**——前者会重新引入 0008 修掉的多用户互相去重。修完把「模型改了必须跑 alembic check」写进常用命令，并让 CI 装上同一道闸（本地与 CI 同口径）。理由：`upgrade head` 只证明迁移能执行，证明不了 schema 与模型一致；这道闸是该类缺陷唯一的机械守卫 |
| 2026-11-27 | §7 补「lint」命令块（ruff check + format，与 CI 第五道门同口径）:ruff 存量清完（144 错全修 + 63 文件重排 + F821 隐性雷——summarizer.py 用 LLMClient 没 import，靠 `from __future__ import annotations` 惰性化才没炸）后装闸防复发；pre-commit 同步挂 ruff。organizer.py 的 E501 单文件豁免登记在 backend/pyproject.toml（prompt 三引号内 4 行中文超宽，折行=改喂 LLM 的字节，prompt 变更不进 lint 批）。字符串字节等价用 AST 探针证明（backend/tmp/probe_ruff_strings.py，HEAD vs 工作树非 docstring 字符串常量多重集全等）|
| 2026-12-15 | §1 交付背景方向词更正：「软件过程技术方向」→「软件系统设计开发方向」（主人明示研究方向已定为「软件系统设计开发」，原检索类/旧方向表述作废；仅改方向称谓，不动定位与架构约定） |
| 2026-12-15 | 文档硬漂移修复（Phase 0 基线收口）：§4 Embedding 行、§5 决策 3 与硬后果、§6 模型路径段由已退役 `bge-large-zh-v1.5` 改为现行本地 `Qwen3-Embedding-0.6B`（2026-11-29 换装，1024 维，query 走 `embed_query` 指令感知，路径由 `.env` 的 `EMBEDDING_MODEL_PATH` 指定；未证实的 Qwen3 窗口数字不写入）；§9.5 台账本行与 README/api/glossary/STATUS/NAVIGATION 行日期更新为 2026-12-15。理由：代码已完成嵌入/转写换装而约定仍写旧模型，照 §5/§6 执行会去配已删除的 bge 权重 |
