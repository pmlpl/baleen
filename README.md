# baleen

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![Vue 3](https://img.shields.io/badge/Vue-3-4FC08D?logo=vuedotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-yellow)

个人智能笔记库：**导入 → 判定 → 入知识库 → 可被追问并给出出处。**

> 名字取自鲸须（baleen）——鲸鱼靠它过滤海水、留下食物。
> 这个项目做的就是同一件事：过滤掉没有价值的内容，留下知识。

## ✨ 这是什么

baleen 解决的是"什么都往里塞、最后找不回来"的笔记问题。

和 Obsidian、Notion 这类「你自己负责整理」的工具不同，baleen 在**导入时**就用三道闸替你过滤——G0 解析（能不能读）、G1 价值（有没有实质内容）、G2 归属（属不属于这个知识库），没价值或不相关的进不来。收进来的每一条都能被追问，且回答**带笔记出处**、不瞎编；库内答不了时兜底联网或用 AI 自身知识二次回答，并标注来源。

除了文档，还能把 **B 站 / 抖音视频直接转成带配图的笔记**（语音转写 + 场景抽帧 + 视觉逐字转录）。本地部署、多用户隔离、每个账号自带 LLM 配置。

## 📷 使用效果

**问答 · 理科交互演示** —— 问物理/数学问题，AI 生成的可交互演示（调参数、看动态过程）直接在对话里运行：

![问答理科交互演示](docs/screenshots/qa-demo.png)

| 笔记阅读（纸墨排版 + 流程步骤条） | 视频转笔记（转写 + 关键帧配图） |
|---|---|
| ![笔记阅读](docs/screenshots/note.png) | ![视频转笔记](docs/screenshots/video.png) |
| **书架（6 列 12 本/页，按视口自适应）** | **我的画像（真实统计 + 主题打标）** |
| ![书架](docs/screenshots/shelf.png) | ![我的画像](docs/screenshots/persona.png) |

## 🔄 核心流程

```
文件导入（pdf / docx / pptx / md / txt / csv / 图片 / 扫描件 PDF / 视频：B站·抖音）
  ↓
G0 解析闸 ── 能不能读出东西？（确定性规则，零成本）
  ↓
G1 价值闸 ── 有没有实质内容？（启发式，近零成本）
  ↓
G2 归属闸 ── 属不属于这个知识库、有没有可复用知识？（一次文件级 LLM 调用）
  ↓
accept / partial / reject  ── reject 可申诉，partial 只抽有价值部分
  ↓
切块（≤400 汉字）→ 向量化（本地 Qwen3-Embedding-0.6B，中英跨语言）→ 混合检索（向量 + 全文 + RRF 重排）
  ↓
追问 + 带出处的回答（SSE 流式，[NO_KB] 时兜底联网/AI 自身知识）
```

## 🧩 已实现的功能

- **多格式文档导入**：PDF（含扫描件逐页视觉识别）、DOCX、PPTX、Markdown（带本地图片）、TXT、CSV、图片（视觉转写）、HTML；`.doc`/`.xlsx`/`.xls` 显式拒绝并给转换提示
- **视频→笔记**：B 站 / 抖音链接导入，Qwen3-ASR 异步转写 + PySceneDetect 场景抽帧 + 视觉逐字转录 + 真嵌图，导入全程白盒进度日志
- **三道准入闸**：G0 解析 / G1 价值 / G2 归属，便宜的先跑早退
- **混合检索**：pgvector 向量 + pg_trgm 全文 + RRF 融合重排，small-to-big 喂给 LLM
- **问答主界面（agent 模式）**：SSE 流式回答、引用笔记出处、会话进 URL、`[NO_KB]` 兜底不拒答、灯箱放大、📎 对话附件（大文件分层分析）、长对话分段摘要（保前缀缓存）、会话按最近活跃排序（每用户只保留最新 50 个）、**会话右键菜单**（重命名/导出 Markdown/删除）、问答复用 agent 工具循环（LLM 自主换词再搜/何时转联网，预算与引用校验在代码层）
- **项目目录问答（学习项目）**：问答页「📁」弹层是 web 版目录浏览器（后端列目录，点盘符逐层进→「选定此文件夹」，名称自动取文件夹名；也可粘贴路径直达；已导入项目点选即用；设置页只做管理），AI 用 `list_dir`/`read_file`/`grep_code` 自己翻项目里的**代码和文档**——不是压成摘要，是按需读原文；项目改了代码，下一问读到的就是最新状态
- **笔记自编辑**：PUT 改标题/正文（含图笔记可编辑，图片位置标记往返）
- **纸篓（软删除）**：删除进纸篓（可放回），30 天自动彻底清理，按账号隔离、换浏览器仍在
- **图片视觉理解**：导入时视觉模型转写进流水线、问答回传原图、SVG 插图沙箱渲染
- **输出格式**：markdown 表格、嵌套列表、**mermaid 流程图/统计图 + ` ```mindmap ` 交互式思维导图**（围栏内写 Markdown 嵌套列表，markmap 引擎渲染，缩放/平移/折叠、全展开自适应高度、懒加载）、SVG 矢量图、KaTeX 数学公式（行内/块级）、**` ```demo ` 理科交互演示**（自包含 HTML 进沙箱 iframe 可交互；笔记导出为自包含 HTML，演示离线照常可玩）、**` ```img ` 生图**（配齐生图三件套后可用，围栏内写提示词，按张计费，每轮最多 1 张）
- **多用户隔离**：用户名+密码+JWT，数据按 `owner_id` 隔离，每用户独立 LLM 配置
- **章程问卷（事实化）**：六道事实题（昵称/年龄段/性别/学历/当前状态/为什么用）→ LLM 推导个性化章程驱动导入整理；**昵称注入问答**（AI 用它称呼你）；**「我的画像」页**（事实可原地编辑 + 八块系统统计 + 主题打标）
- **评测**：G1/G2 真链路评测 + bootstrap 95% CI、检索 R@5 评测、真实导入候选样本自动归档

## 🛠 技术栈

| 层 | 选定 |
|---|---|
| 后端 | Python 3.13 / FastAPI / SQLAlchemy 2 async / arq + Redis |
| 数据库 | PostgreSQL 17 + pgvector（HNSW）+ pg_trgm |
| 向量 | 本地 `Qwen3-Embedding-0.6B`（1024 维，多语言，GPU 加速） |
| 前端 | Vue 3 + TypeScript / Vite / Pinia（渲染：手写 markdown + KaTeX + mermaid + markmap + demo 沙箱） |
| LLM | OpenAI 兼容协议（DeepSeek 等），每用户独立配置 |
| 视频 | Qwen3-ASR-0.6B + ForcedAligner（独立 venv 子进程桥，venv 必须放纯英文路径，如 `D:\venvs\baleen-asr`，GPU）+ PySceneDetect + Playwright（抖音免 cookie / B 站兜底） |
| 基础设施 | Docker Compose（PostgreSQL + Redis） |

## 📁 目录

| 目录 | 内容 |
|---|---|
| `backend/` | Python / FastAPI（API + arq worker） |
| `frontend/` | Vue 3 + TypeScript |
| `docs/` | `api.md`（前后端接口契约）+ `adr/`（技术决策记录）+ `glossary.md`（黑话词典） |
| `eval/` | 评测脚本 + 标注 + 报告（含 bootstrap CI） |

## 🚀 快速开始

**一键启动**（Windows，推荐）：

```powershell
# 自动起 Docker(db+redis) → worker → API → 前端，按序等待健康检查
start.bat
```

**手动启动**：

```powershell
# 1. 起依赖服务（PostgreSQL + pgvector、Redis）
docker compose up -d

# 2. 后端 API
cd backend
uv sync
uv run alembic upgrade head     # 数据库迁移
uv run fastapi dev               # http://127.0.0.1:8000/docs

# 3. worker（导入流水线，另开终端）
cd backend
uv run arq app.worker.worker.WorkerSettings

# 4. 前端
cd frontend
pnpm install
pnpm dev                          # http://localhost:5173
```

> 首次导入较慢：嵌入模型（Qwen3-Embedding-0.6B）冷启动加载，后端启动时后台预热。
> `.env` 配置见 `.env.example`（LLM 网关 / API Key / 嵌入模型路径；Tavily key 在设置页配置）。
> 新注册账号需到设置页配置自己的 LLM API Key 才能导入。
>
> **视频导入的前置**（换机器要重备）：①仓库根外 `models/` 放三个模型目录（Qwen3-Embedding-0.6B /
> Qwen3-ASR-0.6B / Qwen3-ForcedAligner-0.6B，路径可由 .env 的 `EMBEDDING_MODEL_PATH`/`ASR_*` 覆盖）；
> ②转写走独立 venv（qwen-asr 钉死 transformers 4.57.6，不能进主 venv）：**推荐直接跑 `setup.ps1`**——
> 它会自动建好 `D:\venvs\baleen-asr`（纯英文路径；venv 放中文目录会让 qwen-asr 依赖的 nagisa/dynet
> C++ 层 import 即崩）并安装 `torch==2.14.1+cu126` + `qwen-asr`，再把 `ASR_PYTHON` 写进 `.env`。
> 手动等价命令（`--extra-index-url` 保留 PyPI 主索引，别用 `--index-url`）：
> `uv venv D:\venvs\baleen-asr --python 3.13`
> `uv pip install --python D:\venvs\baleen-asr\Scripts\python.exe --extra-index-url https://download.pytorch.org/whl/cu126 "torch==2.14.1+cu126" qwen-asr`
> 然后 `.env` 写 `ASR_PYTHON=D:\venvs\baleen-asr\Scripts\python.exe`。
> 缺了它们：文档导入不受影响，视频导入会在转写阶段报错并给出上面的创建指引。

## 📜 文档索引

完整文档导航见 [NAVIGATION.md](NAVIGATION.md)（点击跳转）。本处只列开工必读：

- [AGENTS.md](AGENTS.md) —— 项目约定，任何 AI 编码代理开工前必读
- [STATUS.md](STATUS.md) —— 系统状态速览（模块表 / 基线 / 已知限制）

## 🧪 测试

```powershell
cd backend
# 需 Docker 容器运行（docker compose up -d）
uv run pytest
```

## 📐 文档一致性

文档只写「现在是什么」，历史交付块按阶段归档在 `backend/delivery/`。
**一致性不靠人记，靠一条命令**：

```powershell
python scripts/doc_lint.py         # ERROR 必须为 0
python scripts/doc_backfill.py --since 2026-11-01   # 漏写的交付块，生成骨架补
```

`pre-commit` 已挂这个闸（`git config core.hooksPath .githooks`，换机器需重装一次）：有 ERROR 提交不进去。

## 📄 License

MIT
