# 黑话词典（glossary）

> 新会话/新读者遇到看不懂的词先查这里；一词一行，真源在外面的按「→」跳。
> 收词标准：本仓库文档/日志/交付块里高频出现、但对新读者不自解释的词。
> 2026-11-26 创建（WorkBuddy 复评报告 C6）。

## 导入流水线

| 词 | 意思 |
|---|---|
| **G0** | 解析层：文件（md/html/pdf/docx/csv/图片/视频…）→ 标准块结构 `parse/` |
| **G1 价值闸** | 启发式预筛「这文件有没有资格当笔记」：空壳/测试文件/壁纸截图直接拒 → `gate/g1.py` |
| **G2** | 「这条内容归不归属本库」的判断位（历史：LLM 判官 → v21 起改 organizer 编辑，ADR 0008） |
| **organizer** | LLM 读笔记契约（`note-format.md`）重写 md：补标题/去噪/组织结构 → `rewrite/organizer.py`。⚠️ **不读 charter**——charter 在 v21 就移出导入流水线（现仅问卷/画像用）；「organizer 读 charter」是过时说法（2026-11-29 对码实测 `organizer.py` 里 charter 引用数=0） |
| **charter（章程）** | 用户个人的知识库契约：问卷答案 → LLM 生成 → 存 `app_settings.charter`；v40 起问卷只问事实（昵称/年龄段/性别/学历/状态/为什么用），偏好由 LLM 推导 → `api.md` §8。**⚠️ v21 起不在导入整理链路上**（organizer 不读它），仅问卷/画像页使用 |
| **父块 / 子块** | 切块两级：检索用**子块**（向量细粒度），回答喂**父块**（上下文完整）——即 small-to-big，ADR 0004 |
| **去重（dedupe）** | 同 `(owner_id, sha256)` 的导入直接复用旧结果；视频删后重导走三分类判据（有 active=真去重 / 只剩 archived=重跑 / 全无=复用旧结论） |
| **parse_status** | source 的解析状态机：pending → ok / error / g2_skipped 等（CHECK 约束是真源） |
| **video_log** | 视频导入的白盒进度日志：`parse_meta.video_log = [{ts, stage, pct}]` 数组，前端全程可见；**worker 阶段往 parse_meta 写新键一律 `video_` 前缀**（G0 落盘自动保留，前缀外例外键见 `pipeline._VIDEO_KEEP_EXTRA`） |
| **SESSDATA** | B 站登录态 cookie（扫码登录落库 `app_settings`，`.env` 回退）：whisper/ASR 视频导入的 B 站访问门票——yt-dlp 路径写 cookie 文件 + 被风控时 Playwright 浏览器兜底过挑战（HTTP 重放无效，TLS 指纹打分）；CC 字幕接口已随字幕路 2026-12-07 废弃（ADR 0007/v51） |
| **纸篓 / archived** | 删除=软删（`status='archived'`+`archived_at`，检索不再命中）；纸篓 30 天 arq cron 自动彻底删；`purge` 只认 archived（防绕过软删毁 active） |

## 检索与问答

| 词 | 意思 |
|---|---|
| **HNSW / trgm** | 向量近似索引 / 文本三元组模糊索引——两条检索路，RRF 融合 |
| **RRF** | Reciprocal Rank Fusion：两路排名倒数融合，本项目 rerank 即此（不引 cross-encoder） |
| **agent loop / 决策树** | 问答两级：L0 确定性决策树（预检→库内→兜底）；L1 agent（LLM 选工具：`search_kb` 换词再搜 / `search_web` 转联网 / 直接答），预算三道闸在代码——「机制与策略分离」是答辩口径，ADR 0010 |
| **[NO_KB]** | 库内答不了的标记行：AI 换行后用联网结果或自身知识继续答（不拒答、防瞎编） |
| **[n] / [引n] / [W n]** | 答案引用标注：`[n]`=检索片段、`[引n]`=用户手动引用的笔记、`[W n]`=联网来源 |
| **digest** | 长会话的冻结分段摘要：第二条不可变 system，保前缀缓存、止静默丢失 → `qa/digest.py` |
| **昵称** | 问卷第一题，存 `app_settings.nickname`，问答 system prompt 注入（AI 用它称呼用户；没填不注入） |
| **缓存命中率** | Σhit/Σ(hit+miss) token 加权；分 overall/库内轮/联网轮三桶——联网轮现抓内容结构性不可缓存，偏低不是 bug |
| **demo 围栏** | ```demo 理科交互演示：模型输出完整自包含 HTML（零外部资源）→ 沙箱 iframe 可交互；**完整文档型 ```html 也自动提升**，片段型保持代码块 → `utils/demo.ts` |
| **沙箱配方** | demo 的安全边界：`sandbox="allow-scripts"` 刻意不给 same-origin（不透明源，parent/localStorage 全抛）+ srcdoc 注入 CSP `default-src 'none'`（网络全禁）+ postMessage 单向高度通道（伪造源被拒）；与 SVG 沙箱（纯静态零脚本）配套成两档 |
| **img 围栏** | ```img 生图围栏（生图批，2026-11-29）：围栏内一行生图提示词，模型**仅用户明确要图时**输出（每轮最多 1 张，FORMAT_GUIDE 烧钱闸）；后端落库前兑现——`service/img/materialize.py` 调生图 API → `store_media` 落库 → 围栏**原位换** `![alt](/api/media/{64hex})`；未配置/失败/超限三路降级为引用行，答案永不因生图失败而失败 |
| **生图模型三件套** | app_settings 的 `img_base_url/img_api_key/img_model`（迁移 0022，与 llm_* 同构）：base_url/model NULL 回退 .env 的 IMG_*；**api_key 不回退**，三项没配齐 `resolve_img_config` 返回 None（按张计费，半配置直接关）；设置页「模型服务」卡下三行 |
| **media URL 复用** | `![alt](/api/media/{64hex})` 是已落库媒体的标准形态：前端 markdown.ts **src 白名单**只认它与 `data:image/*`（外链/伪协议退字面文本，防模型注入）；后端 md_parser 两处 resolver 识别它直接取 key 建 media 节点（存笔记导入**零二次下载/零二次生图费用**） |

## 工程与协作

| 词 | 意思 |
|---|---|
| **画像页** | 章程页扩成的个人页（api.md v41+）：左栏五项事实可原地编辑，右栏八块真实统计（互斥三分口径）+ 主题打标写 `notes.tags`；「我答过的问题」清单带真实 total → `api.md` 画像节 |
| **笔记封面** | `notes.cover_key`（迁移 0023，封面批 2026-11-29）：AI 生成的竖版封面图 media key（国风水墨 1024x1536，主人拍板画风），笔记创建后管线钩子自动生成（三条创建路全收口于唯一创建点，挂 _finish 后 best-effort 失败绝不影响导入；sha 去重不重触发）；LLM 出「画什么」降级=标题本身；存量回填 scripts/backfill_covers.py（幂等可续跑）；null=未生成，书架降级 CSS 假封面 |
| **基线** | 全量 pytest 通过数（当前 **804 passed +1 xfailed**）：唯一真源是 STATUS 里 `基线 **N passed**` 加粗声明；动了测试必须同步升它、STATUS「测试基线」代码块和 CI 的 grep 行（三处，2026-11-30 已入 doc_lint 闸）——只增不降（**随功能整条删除的批次例外**，如 2026-12-07 字幕路废弃批由 837 降至 804，交付块须写明删了什么） |
| **doc_lint** | `scripts/doc_lint.py`：文档一致性护栏，**15 项检查**（契约版本/测试基线/端点数量/日志覆盖/交付块覆盖/速览新鲜度/文档链接/台账统计/清理残留/视图行数 + **防漂移五闸**：文档引用存活・围栏一致性・对码台账・改动耦合・数字副本），pre-commit 拦 ERROR；⚠️ 它只对账**可机械判定**的一致性，判不了「文档描述了一句根本不存在的话」——那类靠 §9.5 对码台账 + 交付前 AI 逐条核对 |
| **交付块** | 每批工作的正式记录（产物表/怎么验的/已知限制），归 `backend/delivery/<月>.md` / `frontend/DELIVERY.md`，格式见 HANDOFF §4——没写交付块的交付不算交付 |
| **ADR** | 架构决策记录 `docs/adr/00XX-*.md`：为什么这么定 + 不这么定的理由，答辩素材 |
| **台账 / 挂账** | 台账=持续登记的结构化记录（缺陷台账 `eval/analysis/defects_ledger.*`）；挂账=已识别未拍板的待办（列 STATUS 未决/日志悬着节） |
| **断点续跑记录** | `eval/runs/quality_scan_llm_state.json`：质检 LLM 终审做过的笔记 id 列表，重跑跳过不重复烧 token |
| **协调方** | 跨会话的整合角色：STATUS 速览维护者、终验独立复跑、并发工作区提交仲裁（见 HANDOFF §0.3） |
| **终验** | 协调方对任一会话交付的独立复核：全量 pytest + doc_lint + build + 探针——工作区绿 ≠ 提交树绿，必须独立跑 |
