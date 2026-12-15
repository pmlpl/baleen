# baleen 系统状态速览

> **全系统状态地图**：模块表 / 测试基线 / 已知限制 / 未决问题。★ 新会话或迷路时只读「当前状态速览」一节。
> 文件内代码路径除特别说明外，均相对于 `backend/`。交付块归档在 `backend/delivery/`（见文末索引），格式按 `HANDOFF.md` §4。
>
> 2026-11-07 拆分原因：原文件 1584 行 / 118 KB，速览与全史混在一处，
> 导致「速览说做完了、下面没有交付块」这类漂移查不出来。

---

## 📌 当前状态速览（★ 新会话只读这一节就够，维护者：协调方）

**最后更新**：2026-12-15（**Phase 2 第二批：多答案口径落地 + 扩题候选覆盖 81 篇**——`_retrieval_common` 多答案 `||` 按路径根配对防跨乘；逐条查 DB 原文扩展正式 8 题（q06/q07/q09/q10/q13/q16/q17/q18）；多答案口径重跑 18 正例：纯向量 300 档 R@5 94.4%/R@10 100%/MRR 0.789/top1 66.7%、生产混合 R@5 94.4%/R@10 100%/MRR 0.755/top1 66.7%（同日单答案旧值 72.2%/88.9% 保留历史报告），报告 `eval/runs/*_2026-12-15_multigold.md`；新建候选集 94 条覆盖 81/81 篇 + 复核单（**待主人复核·非正式成绩**，候选生产混合基线 R@5 80.9%/R@10 96.8%/MRR 0.528/top1 30.9%，报告 `eval/runs/retrieval_candidates_eval_2026-12-15.md`），详见 `eval/DELIVERY.md` 本批交付块与本日日志；此前 **Phase 2 第一批：检索评测修复 + 现行重跑**——修掉 `path_hit` 祖先根块反向前缀、q08/q18 陈旧标签，新增生产混合检索评测脚本并重跑 81 篇（单答案口径纯向量 300 档 R@5 72.2%、生产混合 R@5 88.9%，历史报告 `eval/runs/retrieval_eval_2026-12-15.md`）；此前 **Phase 0 基线收口 + 文档对齐批**：12-07 v51/v52 待提交批次按 §9.5 对码收口——api.md 行为断言修正（SESSDATA 消费者/400·503/超长失败呈现路径）、README/.env.example 视频 ASR venv 前置对齐 setup.ps1（纯英文路径 `D:\venvs\baleen-asr` + `--extra-index-url`）、AGENTS 嵌入模型 bge→Qwen3-Embedding-0.6B 硬漂移修复 + ADR 0012 补记、eval 旧机器路径与历史口径注清理、研究方向口径更正为「软件系统设计开发方向」、交付块与 12-15 日志补齐；Docker 起后实测：开发库与空库均 804 通过、1 xfailed、alembic check 绿、ruff check/format 绿、doc_lint 0/0（worker.py 一行 ruff format 已由协调方格式化通过），详见 `backend/delivery/2026-12.md`；此前 **字幕路废弃批（v51，主人指令「转出来的内容完全不对，直接不用」）**：B 站 CC/AI 字幕导入整条删除——视频导入统一走 whisper/ASR 深度路。`bilibili.py` 字幕抓取全家（`fetch_bilibili`/`_build_markdown` 等）删，URL 工具 `extract_bvid`/`sanitize_filename` 留（whisper 路在用）；`upload.py` 删 `mode` 字段+字幕同步分支；`worker.py` 删字幕分支（`extract_and_import_video` 的 `mode` kwarg 留作已弃用参数防 Redis 在途旧任务 TypeError，同 sessdata 先例）；测试净 -33（837→**804 passed**（另 1 xfailed），ci.yml grep 门+本基线闸双处同步）；前端 VideoView 删「字幕快速」radio 单入口直走 ASR，vue-tsc/build 0；ADR 0007 标已废弃（保留选型历史）；SESSDATA/扫码登录/B 站浏览器兜底**原样保留**（whisper 路风控门票）；**同日长视频上限批（v52，主人 141 分钟教程被 90 分钟硬闸拦下）**：正常导入轨 90→**180 分钟**（`get_settings().asr_max_duration_s or 10800`，`.env` `ASR_MAX_DURATION_S` 可再放大；GPU 转写 ~30× 实时，180 分钟全程 ~40 分钟在 worker 2h 内），抖音轨同数；B 站风控 Playwright 兜底 60 分钟**不动**（独立保守档）；钉测试假数据 7200→14400s；api.md v52/已知限制 10 同步；**此前 2026-12-02 项目收尾全库对码批（主人收尾指令「全面检查文档是否落后于最新代码」）**：五区语义对码全绿——api.md 41 端点逐条比对路由+SSE/设置/browse 断言抽查一致、README/NAVIGATION/AGENTS/HANDOFF 门面断言一致、deployment-checklist 四处行号逐处打开复核全准、ADR/note-format/交付记录最新批/仓库外三区（日志 README+解释文件 HTML+论文工作台）核毕；新抓并修 8 处：解释文件「混合检索四件套」bge→Qwen3-Embedding-0.6B 与「CurrentOwnerDep」deps.py:68→67、论文工作台「733 基线」→837、在途批交付块「16 项检查」→15、doc_lint 新增 subprocess.run 补 check=False（ruff scripts/ 13=HEAD 13，0 新违规成立）、.env.example 四处旧机器路径→D:、config.py/embed 三处 bge 残留注释→Qwen3 口径、视频超限文案 60→90 与阈值对齐（双轨定案：B 站兜底维持 60 保守，已知限制 10 收口）；本机全量实测与基线声明逐字一致（837 通过、1 xfailed；容器起 + 环境变量临时覆盖嵌入路径，未碰 .env）；⚠️→✅ `.env:27` EMBEDDING_MODEL_PATH 已按主人明示（「你改」）指向 `D:\Perjects\智能笔记库\models\Qwen3-Embedding-0.6B`（目录搬家余波收口，应用与测试直读 .env 无需环境变量覆盖）；doc_lint 0/0；此前 **CI 报错修复批（主人转发 CI 邮件）**：两红——①workflow pytest 摘要门的 grep 还钉着 796(基线第三处声明,双处同步盲点又踩,这次补进 doc_lint 成第三处基线闸+2 自证测试,根治)②我 v48 批测试里硬写 Windows 尾反斜杠 `proj\` 测归一化,Linux 的 normpath 不把 \ 当分隔符→422 是对的,测试改用 os.sep;顺带修一处不自洽断言:test_create_rejects 断言「全库空」被**主人的真实项目 learn-claude-code 打翻**(主人真在用新功能!)→改断「幽灵不在库里」,教训=测试不许靠开发库恰好干净/恰好脏;另:我用 t.index("def fake_read") 清死代码时误删 280 行(grep 目标在原文件就有同名),git checkout 恢复后干净重写——**改共享文件前先确认锚点唯一**;+2 闸自证测试,基线 837 不变;此前**项目导入改成 web 版目录浏览器（v50）**：主人三连反馈「为什么是输入名称和文件路径的?难道不是打开资源管理器选择文件夹吗?名称肯定就是文件夹名称了」——名称输入框删掉(POST name 可选,缺省=末段文件夹名)+弹层改成地址栏+目录列表逐层点选+「选定此文件夹」(浏览器拿不到文件夹对话框的绝对路径,所以由本机后端列目录,新端点 GET /api/projects/browse,⚠️任何登录用户可浏览目录名,公网部署前必须收紧);UI 探针 10/10,基线 833→837;此前**项目问答形态修正（v49）**：主人验收两连反馈——新会话点不了「📁」+点了弹毛玻璃空壳黑遮罩;根因=导入入口放错位置(设置页)+弹层自带样式副本用了不存在的 --paper 变量(面板透明=空壳)+遮罩自调 32% 浓墨;修=弹层改用全局 .slash-menu card 零副本+导入移进弹层(名称+路径+导入即选中,设置页只留管理)+新会话可选(ChatRequest.project_id 只在建新会话时生效,首问就带项目;已有会话传了忽略,切换走 PATCH)+会话详情回 active_project_id/name 回显 chip;+3 测基线 830→833,UI 探针 9/9;此前**项目目录问答落地（ADR 0011）**：主人拍板形态=设置页项目列表（只存名称+路径，不复制文件）+问答页「📁」选用（整段会话带项目）；agent 加 `list_dir`/`read_file`/`grep_code` 三工具（`project_tools.py`，路径沙箱/排除目录/大文件分页）+ 项目文件树作为独立 system 注入（**绝不进 `llm_content`**，否则每轮重放烧穿上下文，测试钉死）；未选项目行为与 v47 字节一致；测试抓出两个真缺陷=绝对路径判定须在剥斜杠之前（`/etc/passwd` 会被剥成相对路径放行）+「bad args」闸只认 `query` 误伤项目工具；迁移 0024，api.md v48，基线 796→830；此前导入进度面板完成自动收起:书架导入后 imports 从不清空,面板永远悬着须 F5 才消——全部成功批 5s 自动清空,有「失败/处理完成但没有生成笔记」批保留+标题栏 × 手动关(信息不能丢);此前书架题签悬停滚动修复:系统开「减少动态效果」被全局 reduce 规则压死,给功能滚动加豁免(hover 触发非装饰,reduce 用户也要读全长书名);此前转写引擎换装 Qwen3-ASR-0.6B：faster-whisper turbo 退役,独立 venv 子进程桥 asr_bridge/asr_worker,30s×bs4 共载 ForcedAligner 峰值 4150MB,真实抖音视频端到端验证通过(CER 5.12% vs turbo 6.98%,turbo 权重已删);此前文档对码清场:4 处真漂移全修+否定语境豁免;此前 doc_lint 升级:三条防漂移闸(文档引用存活/围栏一致性/对码台账)+21 条闸自证测试,首次运行抓出 STATUS 裸路径 ERROR 与 note-format 围栏缺失 WARN;此前 P0.5 三块大石头全部落地——石头③:QaView.vue script 898→509 行拆五个 composables(消息收发 useChatSend 早已拆/会话管理 useChatSessions/斜杠+引用笔记 useSlashAndPicker/附件 useChatAttach/草稿+URL useChatDraft),页面只留编排与模板绑定;验证 vue-tsc+build+巡检 22 项+问答页专用探针 18 项+真实 SSE 端到端 10 项全绿,死 CSS/孤儿函数各 0;探针自证纪律=同一探针在 HEAD 版前端也跑一遍(1 条 FAIL 判明系探针语义写错非回归);此前 P0.5 石头②:organize_note 双模式拆分——文本路/视频路各一个 `_text_plan`/`_video_plan` 产 `_PromptPlan`,公共骨架 `_run_rewrite` 只管调 LLM/纠错重试/降级/预算;`organize_note` 变 20 行模式分发,E501 prompt 豁免保留;验收=HEAD 旧实现 prompt 逐字节对拍 9 场景全一致,基线 785;此前 P0.5 石头①:run_import_async 五 stage 拆分——等价重构,先写 5 条等价性测试拆前跑绿再拆,主体只留编排+五个 `_stage_*` 工序函数,封面钩子仍挂 `_finish` 后;验收=HEAD 旧实现 SQL 轨迹逐条对拍 8 路径全一致,基线 780;此前笔记封面批:全来源(导入/视频转笔记/QA 存笔记)笔记创建后自动生成国风水墨竖版封面(主人拍板画风,1024x1536;迁移 0023 cover_key+管线钩子挂 _finish 后三路收口+LLM 出「画什么」降级标题+三件套闸+失败绝不影响导入;存量 71 篇 scripts/backfill_covers.py 回填;书架真封面图层+题签叠图+真封面隐藏随机书脊色条,无 cover_key 零改动降级 CSS;推理网关 max_tokens 16000 防 reasoning 烧穿/垃圾输出(吐 `<br>`)判废降级);此前生图去水印:payload 恒带 watermark=False,识图双盲验旧图水印实锤/新图零水印;CI 首跑红修复:test_e2e 范数断言 1e-3 撞 bf16 舍入→5e-3+grep 门 760→762 双处同步;此前笔记页 LaTeX 公式渲染+笔记正文重复渲染修复;此前生图模型全链落地:设置三件套(0022)+```img 围栏兑现(三路降级)+src 白名单渲染+存笔记 media key 复用零二次费用,基线 760;此前同日:优化专家双审计三批落地——审计定论「不是屎山 7.5/10」;更早 11-29：嵌入模型换装 Qwen3-Embedding-0.6B——三模型实测拍板,跨语言召回根治；此前 11-28：拖书拖影去字、存笔记两段 LLM 等待补加载反馈、流式中途断流带真实原因上抛、理科交互演示:```demo 围栏+沙箱 iframe+笔记导出自包含 HTML、输出上限按模型上限+对话帧+钉底修复、SVG 截断 8000+角标、流程图 A+B 混用、帧筛选判定升级、视频整理失败不入库、思维导图全展开、mermaid 塌图防护、ruff 清债 + CI/pre-commit 第五道门、alembic check 第四道门）

| 日期 | 批次 | 一句话 | pytest |
|---|---|---|---|
| 2026-12-07 | **字幕路废弃批（v51，主人拍板：CC 字幕转出的笔记内容不可靠，直接不用）** | `POST /api/sources/url` 删 `mode` 字段（whisper/ASR 成唯一视频导入路，旧客户端多发 `mode` 被 Pydantic 忽略不炸）；`bilibili.py` 字幕抓取全家删除只留 `extract_bvid`/`sanitize_filename`（whisper 路在用）；worker 删字幕分支（`extract_and_import_video` 的 `mode` kwarg 留作已弃用参数值被忽略——防 Redis 在途旧任务重启后 TypeError，同 sessdata 先例）；测试净 -33（字幕用例删，extract_bvid/sanitize_filename 覆盖保留）；前端 VideoView 删「字幕快速/whisper 深度」radio+CSS 单入口直走 ASR；ADR 0007 标已废弃（保留选型历史不物理删）；SESSDATA/扫码登录/B 站浏览器兜底全套**原样保留**（whisper 路风控门票，非字幕路产物）。全量 **804 passed**（另 1 xfailed；由 837 净减 33）；ci.yml grep 门+基线双闸同步；vue-tsc/build 0 | 804 |
| 2026-12-07 | **长视频导入上限批（v52，主人 141 分钟教程被 90 分钟硬闸拦下）** | 正常导入轨（B 站 yt-dlp + 抖音 Playwright 下载）**90→180 分钟**：`video_extractor` 钉死的 `MAX_WHISPER_DURATION=5400` 改 `get_settings().asr_max_duration_s or 10800`；config 新键 `asr_max_duration_s`（0=默认 180 分钟，`.env` `ASR_MAX_DURATION_S` 秒数可再放大——141 分钟教程 GPU 全程 ~40 分钟，worker 2h 上限内）；B 站风控 Playwright 兜底 **60 分钟不动**（独立保守档）；超限文案带新上限分钟数并指路 .env；钉测试假数据 7200→14400s（1 条，基线不变 804）；api.md v52 | 804 |
| 2026-11-30 | **CI 报错修复批（主人转发 CI 邮件）** | push 后 CI 红(run 46426267952,仅 pytest 一步红,frontend/alembic/doc_lint/ruff 全绿)。**两红**:①workflow `grep -qE "^796 passed"` 摘要门——基线第三处声明只同步了 STATUS 忘了 workflow(CI 教训记忆里明写「基线数与 STATUS **双处同步**」,doc_lint 只对文档不对 workflow 所以抓不到)→ grep 改 837,并把**第三处基线闸补进 doc_lint**(check_test_baseline 读 workflow grep 数字与 STATUS 比对,不同步即 ERROR)+2 自证测试(干净仓库绿/改歪必红),从此这个盲点有闸;②v48 批 `test_create_list_delete_roundtrip` 硬写 `root+"\\"` 测尾分隔符归一化——Linux 的 `os.path.normpath` 不把 `\` 当分隔符(是文件名一部分,isdir=False→422 是**正确行为**)→ 改 `root+os.sep` 跨平台。**顺带修不自洽断言**:`test_create_rejects_missing_directory` 断言列表全空,被主人真实项目打翻(主人真用新功能加了 learn-claude-code)→ 改断「幽灵不在库里」;教训=测试不许靠开发库恰好干净/恰好脏(与 CI 空库坑③互为镜像)。**过程事故**:用 `t.index("def fake_read")` 定位清死代码,原文件 fence 测试本有同名函数→把中间 280 行 23 个测试误删,git checkout 恢复后重新干净追加;教训=**文本手术前必须确认锚点在全文唯一**。基线 837 不变;doc_lint 0/0(含新闸);31 项闸自证全过 | 837 |
| 2026-11-30 | **项目导入改成 web 版目录浏览器（v50，主人验收三连反馈）** | 主人:「为什么是输入名称和文件路径的?难道不是打开资源管理器选择文件夹吗?名称肯定就是文件夹名称了」——两个点都改:①**名称输入框删掉**,`POST /api/projects` 的 name 改可选,缺省=路径末段文件夹名;②弹层改成 **web 版目录浏览器**(地址栏+目录列表逐层点选+「选定此文件夹」)——浏览器安全模型拿不到文件夹选择对话框的绝对路径(webkitdirectory 只给相对路径),项目问答必须拿真实路径让后端直接读磁盘,所以由本机后端列目录,新端点 `GET /api/projects/browse`(?path= 空=盘符根;entries 只列子目录名,$ 开头/符号链接不列;不存在 422 中文;⚠️任何登录用户可浏览本机目录名(只名不含内容),本机部署可接受(与 B1/B2/B4 descope 同依据),公网部署前必须收紧已写进 deployment-checklist 待补);弹层形态=盘符根列盘符/地址栏粘贴回车直达/↑上一级/已导入项目列表仍可点选;「已添加过(400)」不报错直接选中那一条。+4 测,基线 833→**837**;UI 探针 **10/10**(盘符根/地址栏导航/进子目录/选定即选中 chip 且名称自动=文件夹名/取消/设置页无表单/收尾清干净);vue-tsc 0 | 837 |
| 2026-11-30 | **项目问答形态修正（v49，主人验收两连反馈）** | 主人报障:①新会话点不了「📁」导入项目(按钮被无会话禁用+导入入口放在设置页);②就算有会话,点开只有「毛玻璃空壳+黑遮罩」——取证三根因:弹层自带样式副本用了**不存在的 `--paper` 变量**(实际叫 `--panel`,`background: var(--paper)` 整条失效=面板透明空壳)、遮罩自调 32% 浓墨(偏黑)、按钮设了会话门槛。**修法**:①弹层改用全局 `.slash-menu.card`+`.picker-mask`(与笔记选择器/斜杠菜单同一套,零样式副本——正是审查批 C2 挂账「.slash-* 样式副本」的同款坑);②**导入移进「📁」弹层**(名称+路径+「导入」,导入成功即选中;设置页删添加表单只留列表+删除=管理,同功能一个入口);③**新会话可选**:`POST /api/qa/chat`(含 stream)请求体新增 `project_id`(**只在 session_id 为空时生效**——新会话创建即选上,首问就带项目上下文;已有会话传了忽略,切换走 PATCH;别人的项目静默忽略不炸首问);④`GET /api/qa/sessions/{id}` 新增 `active_project_id/name`(打开会话回显 chip)。前端:useChatSend 首问带 project_id、useChatSessions 新对话清空/打开回显。**UI 探针 9/9**(新会话可点/弹层实体/遮罩浅色 rgba(20,24,33,.18)/导入表单/导入即选中 chip/取消回纯问答/收尾清干净);顺手清掉 fastapi dev 孤儿子进程(杀父留孤,socket 被死 PID 持有的坑)。+3 测,基线 830→**833** | 833 |
| 2026-11-30 | **项目目录问答（ADR 0011，主人拍板形态）** | 主人要用 baleen **学习一个项目**（一边问一边让 AI 讲项目里的代码和文档），但 📎 附件只能传单个文件、且 40000 字符处被 map-reduce 压成要点报告——目录结构/文件边界/代码与文档的对应关系全丢，AI 只能在摘要上打转。**照 Claude Code 的做法（上网核实）：不压缩，给工具自己翻。** ①数据：新表 `projects`（只存名称+绝对路径，**不复制文件不入库**）+ `qa_sessions.active_project_id`（迁移 0024，FK `ondelete SET NULL`）；②端点：`GET/POST/DELETE /api/projects` + `PATCH /api/qa/sessions/{id}/project`（api.md §6b / v48）；③`app/service/qa/project_tools.py` 三工具 `list_dir`/`read_file`/`grep_code`（路径沙箱拒 `..`/绝对路径/符号链接逃逸、排除 19 个目录、二进制不进树、>256KB 强制分页、纯 Python 不引 ripgrep）；④**项目文件树只作为 agent 的一条独立 system 注入，绝不进 `llm_content`**——那份会被固化后每轮重放，一棵 15k token 的树在 20 轮会话里烧 20 次（`test_projects.py` 钉死这条不变量）。未选项目 = 工具不注册、system 无项目段、**行为与 v47 字节一致**。**两个测试抓到的真缺陷**：绝对路径判定必须在剥斜杠之前（否则 `/etc/passwd` 被剥成 `etc/passwd` 放行=真实沙箱逃逸）；原「bad args」闸只认 `query` 会把项目工具（参数是 `path`/`pattern`）误判成参数缺失、永远走不到工具分支。挂账二期：图片走视觉通道、explore 子代理。**真机 e2e 两个后续**：①deepseek-flash 对项目问题一轮并发读 14 个文件,默认 6 步/120s 预算首问即耗尽→回落决策树把项目上下文整个丢掉(答案变搜网猜的)→ 项目模式预算上浮 `PROJECT_MAX_STEPS=12`/`PROJECT_TIME_BUDGET_S=240`(只上浮不调低,不选项目与现状一致),修后真机端到端探针 13/1(唯一 FAIL 系探针双删同会话的 404):agent 真读文件、答案是真项目结构还自带分层 mindmap、`llm_content` 不带项目树标;②主人设置页当前模型 `sensenova-6.8-flash-lite` 被 api.deepseek.com 400 拒(该网关只收 deepseek-flash/deepseek-v4-pro),e2e 时临时切 deepseek-flash 跑完已恢复原值——**问答页当前会 500,需主人换模型**。**+34 测**（project_tools 22 + agent 门控 6 含预算上浮 + projects API 6），基线 796→**830** | 830 |
| 2026-11-30 | 导入进度面板完成自动收起 | 主人现场:「导入完成之后上面的信息队列不会自动消失,要页面刷新,遮挡了笔记本」——取证=importFiles 的 finally 只置 importing=false 与刷新书架,**从不清空 imports**,面板 v-if=imports.length>0 永远悬着。修=全部成功批完成 5s 自动清空(AUTO_DISMISS_MS,不遮书架);有「失败/处理完成但没有生成笔记」批保留(信息不能丢)+标题栏 × 手动关(dismissImports);新一批先清旧定时器;ImportItem 加 producedNote 区分已入库/没生成笔记。探针 8/9(全成功批≤9s 自动消失实锤+失败批保留×可关;1 项为探针自身裸 fetch 未带 token,笔记已手动 purge 净);vue-tsc 0;build 过 | 796 |
| 2026-11-30 | 书架题签悬停滚动在减少动效下被禁（修复） | 主人报障「笔记标题悬停滚动没有了,硬刷新也不行」——探针三轮取证机制正常（--overflow 类 10/10 挂、hover 命中、动画 running、实测 1.5s 位移 53.6px），最终 **Playwright 模拟 `prefers-reduced-motion=reduce` 复现：+0.0px 不动**——根因=主人系统开了「减少动态效果」，`styles.css` 全局 reduce 规则把题签滚动一并压死。修=该规则内加**功能豁免**：题签滚动不是装饰动效而是「读全被截断标题」的功能滚动（hover 才动=用户主动触发非自动播放），`.book-title--overflow:hover .book-title-text` 高特异性恢复 duration/iteration，其余装饰动画照旧尊重 reduce；注释从「涉及题签」改列豁免说明。验证=reduce 模式 -46.7px 在滚+no-preference 照常+build 绿+巡检 22/0 | 796 |
| 2026-11-30 | **转写引擎换装 Qwen3-ASR-0.6B**（faster-whisper turbo 退役） | 主人 11-30 选型拍板（证据链 `eval/runs/asr_model_selection_2026-11-30/`：40 条 FLEURS 中文,归 CER **5.12% vs turbo 6.98%**,逐条赢 14/输 1/平 25;体积 1.8G vs 1.6G）→ 本批接入生产。**架构**：`qwen-asr` 钉死 transformers==4.57.6 与主 venv 5.21.0 冲突（5.21 加载权重静默全 MISSING,必须看 LOAD REPORT）→ 独立 venv `backend/.venv-asr`（torch 2.14.1+cu126,gitignore）+ `asr_bridge.py` 子进程桥（每视频一次,退出释放显存,与常驻 embedding 1.2GB 错峰）+ `asr_worker.py` CLI（结果走 UTF-8 文件不走 stdout——Windows GBK 会炸）。**显存定档（长块实测,短条数字对生产不成立）**：180s 粒度单批峰值 7103MB 必炸 → **30s 预切 × bs4=120s/批,共载 ForcedAligner 峰值 4150MB、29.8× 实时**（降级档 bs2 3707MB 由子进程自动重试）;静音密集短块按平均块长自适应放大批量（拼接音频 7.5×→10.7×）。**时间戳**：生产 `{start,end,text}` 硬依赖 → 配 ForcedAligner-0.6B（return_time_stamps=True,包内 180s 上限+低能量切分）;`build_segments` 镜像包分词规则把逐字时间戳回映射成句段（标点保留,失配降级用词拼接绝不返回空）。**两个环境坑**：nagisa import 即加载 dynet 模型,dynet 读不了中文安装路径 → `_stub_nagisa()` 朴素分词 stub（时间戳仍有效,只影响日文词界）;GPU→CPU 降级梯 cuda/bs→cuda/半批→cpu 在子进程内。**配置**：`ASR_MODEL_DIR/ASR_ALIGNER_DIR/ASR_PYTHON` 全留空自动派生（仓库根外 models/ + backend/.venv-asr）,.env 零改动。**端到端实测**（抖音 Kubernetes 教学视频 1005s 重导,旧笔记留纸篓对照）：转写 96s（≈10.5× 含加载）→LLM 校正 24/24 全中零漏（turbo 同视频 15 处;英文专名两引擎同病——Qwen 优势在中文同音字,滑错 1 处 vs turbo 4 处）→16 图按时间戳对章正确→笔记 14546 落库（8 章/69 chunks/quality=core）。turbo 权重已删（1.5G）;`faster-whisper` 包经主人确认移除（连带 ctranslate2,并顺手清掉主 venv 里 36 个基准测试漏装的野包——hydra-core 还自注册 pytest 插件被无意加载）。测试:turbo 参数断言 4 条退役→`test_asr.py` 15 条(段构造 8+桥 7),ruff check+format 全绿 | 796 |
| 2026-11-30 | 文档对码清场（4 处真漂移 + 否定语境豁免） | 主人问「还有落后文档吗」→ 按昨天建的机制实跑（改动耦合闸点名 → 逐条对码）。**4 处真漂移**：①`note-format` §7「rewrite 后加格式校验/修正失败标记人工复核」**从未实现**（全库零落点）→ 改现状表+不做的取舍说明；②同文附录 §2 编号/H1H4H5 仍指 `outline.py`，主链路早在 v21 搬到 `organizer.py::renumber_headings_in_blocks`（`needs_rewrite` 在 organizer 引用数=0，outline 只剩存量回填脚本用）→ 逐行标注「主链路/仅回填/不判」；③`STATUS` 模块表「6 表 + 0002_*」实为 **11 表 + 迁移到 0023**；④`README` 按库名写「markmap 思维导图」（实际围栏名是 ` ```mindmap `）且漏 ` ```img ` 生图 → 一并修正。**核实通过未改**：api.md 引用只在变更记录区（历史事实不回改，v27 video_log 三埋点在昨日拆分后仍全在）、glossary 全部断言、NAVIGATION 检查项数。顺带：`AGENTS` 新会话清单第 1 条「读 `docs/architecture.md`（若已存在）」指向一个从不存在的文件 → 改为指向 STATUS+NAVIGATION 并注明别去找。**新增 `_negated_ref` 否定语境豁免**：密集扫描报 4 条断裂全是假阳（历史记录「删 charter.md」×3 + 「architecture.md 不存在别去找」），提及不存在的文件本身就是正确内容 → 引用前后 60 字符含否定词即豁免；3 条测试钉死含「无否定词仍须报 ERROR」防后门。闸自证 26→**29 passed**；全量 **785 passed**（跑前 baleen db/redis 容器没起 → 228 skipped，起容器后恢复） | 785 |
| 2026-11-29 | doc_lint 升级：三条防漂移闸+闸自证 | 主人问「doc_lint 这个没用吗」——有用但漏了一整类：原 10 项检查全是机械可数（数个数/比日期/查文件在不在），**没有一条判断「文档描述的行为还成不成立」**。最硬例证：note-format 附录写「编号规则→`outline.py number_headings()`」，主链路早在 v21 搬到 `organizer.py`，doc_lint 判 PASS 因为**文件确实还在**——文件存在≠职责还在，是静态检查盲区根心。**加三闸**：①`check_doc_code_refs` 活文档文件/符号存活（git ls-files 建索引支持短路径 + 定向符号索引；文档称 A 有 S 而实际在主链路 B → WARN「已迁至主链路」）②`check_fence_drift` prompt 教的产品围栏必须都在 note-format §3 登记 ③`check_doc_review_ledger` 机器判不了的凭空断言靠人工，AGENTS §9.5 台账超 90 天 WARN。**闸必须自证**：`scripts/test_doc_lint_checks.py` 21 条「注入假漂移必须报红」，自证过程抓出闸自己的真 bug（短路径兜底后跳过符号检查=逃避后门，已修+钉死测试）；另一个假阳教训（窗口 200→40 字符+连接词白名单，6 条误报归零）。**接线三处**：CI 单列一步（testpaths 不含 scripts）+ pre-commit + AGENTS/NAVIGATION 文档。首次运行抓 ERROR 1（STATUS 裸写 probe_patrol.py 路径）+ WARN 2（围栏缺 mindmap/img、缺台账），全部修完；note-format §3 顺带补 html 围栏+图片 src 三形态。**全面复扫**：14 份文档 0 断裂 0 退居离线，仅 1 处顺带提及型错配。**能力边界写在交付块**：抓不到「文档描述了一个不存在的环节」，那只有人工对码 | 785 |
| 2026-11-29 | P0.5 石头③：QaView.vue script 拆五 composables | 审计残余第三条（前端最大，`QaView.vue` script **898 行**、模板 360 行、scoped 样式 270 行）。**按真实边界拆，不为凑行数硬拆**（AGENTS §9 教训：「拆到 1890 → 又长回 2482 → 再拆到 832」的循环 + `send()` 读写 16 个父状态证明硬拆会造更脆的架构）：`useChatSend`(早已拆/SSE 收发) + 新增 `useChatSessions`(列表/打开/新建/重命名/删除)+`useSlashAndPicker`(斜杠命令+引用笔记选择器)+`useChatAttach`(文档/图片两通道附件)+`useChatDraft`(草稿 localStorage+URL 同步)；全部「接收父组件 ref 共享同一份状态、不做 props 管道」，页面只留编排与模板绑定 → **script 898→509 行**（1000 闸内，无豁免）。**验证四层**：vue-tsc 0 + build 绿；巡检 `tmp/probe_patrol.py` **22 PASS/0 FAIL**（笔记页渲染链未受牵连）；新写问答页专用 `tmp/probe_qa_stone3.py` **18 PASS/0 FAIL**（斜杠弹菜单/过滤/Esc 关、/检索 开选择器列 8 候选、附件挂 chip/× 删/Backspace 逆序删、/存为笔记无会话安全早退、刷新恢复草稿、侧栏+新对话按钮）；真实 SSE 端到端 `tmp/probe_qa_e2e.py` **10 PASS/0 FAIL**（真发一问 → thinking 行 → 流式正文 70 字 → sending 复位 → URL ?session=N → 侧栏 49→50 → 缓存行 deepseek-flash·32.0%）。**死 CSS 0 / 孤儿函数 0**（C2 批教训机械清点）。**探针自证**：同一版问答探针在 **HEAD 版前端也跑一遍**，同样 17/1 且逐条一致 → 判明那 1 条是探针语义写错（`executeSlash` 先清 input 再 run，所以经 /检索 进 picker 时 `draftBeforePicker` 必为空串，HEAD 同款），**不是拆分回归**，已按真实语义改正。785 passed（纯前端零基线变动） | 785 |
| 2026-11-29 | P0.5 石头②：organize_note 双模式拆分 | 审计残余第二条（视频/文本两套 prompt 与分支混在一个 200 行函数，cc41）。**遵守等价重构纪律**：拆前先在旧实现跑绿 5 条 `TestModeSeparation`（文本路 system 与契约本体逐字相同且不含视频规则/视频路 system = 契约+规则恰好一份/重试纠错消息形状跨模式一致/公共结果字段跨模式一致/organizable=false 早退两模式一致）。**拆法**：`_text_plan`/`_video_plan` 各产 `_PromptPlan`(messages+stats+basis)，公共骨架 `_run_rewrite`（调 LLM/纠错重试/降级/预算自适应）只消费；辅助 `_diagram_suffix`/`_blocks_from_markdown`/`_apply_diagram_gate` 三件按职责抽出，`organize_note` 变成 20 行模式分发。E501 单文件豁免注释保留（prompt 三引号中文）。**验收=prompt 字节对拍**（`tmp/probe_stone2_equiv.py`：HEAD 旧实现 vs 新实现，9 场景含预算截断/output_budget/max_tokens 优先级/JSON 纠错重试/结构图摘除/视频多模态）：喂 LLM 的 messages 逐字节全一致+结果字段全一致。785 passed | 785 |
| 2026-11-29 | P0.5 石头①：run_import_async 五 stage 拆分 | 审计残余第一条（`pipeline.py:242` 单函数 419 行 cc78 状态机全叠在一个 try）。**纪律=等价重构**：拆前先在旧实现跑绿 5 条等价性测试（dry-run 与真跑判定逐字段一致/七段 stage 顺序/G1 拒早退/去重短路两段/ImportResult 字段快照，全部只钉可观察契约、不 import 私有函数）；再拆成 `_stage_claim/_stage_parse/_stage_g1/_stage_organize/_stage_persist` + `_dry_run`，主体只留编排（打点/早退分发/异常收口），`_finish`/`_capture_info` 未动、封面钩子仍在 `_finish` 后（源码级测试全绿）。**验收=SQL 轨迹逐条对拍**（`tmp/probe_stone1_equiv.py` 用 `git show HEAD:` 载旧实现同场跑，比对 ImportResult+每条 SQL 含顺序）：8 条路径全一致（含 G1 拒/去重短路/video 整理失败抛错/普通文件降级），全量 780 绿 | 780 |
| 2026-11-29 | 笔记封面批（全来源生图封面） | 主人发现生图与知识图不沾边后,锁定生图正确用武之地=书架封面(71 篇全无封面,CSS 假封面)。**批0 打样**:主人拍板画风 A 国风水墨,尺寸 1024x1536 网关实测可用(client 加 size 参数,顺带交付挂账 P2);坑=推理网关 max_tokens 120 被 reasoning 烧穿→截断/吐 `<br>` 碎片,16000+垃圾判定(无汉字/带标签)+截断重试一次。**后端**:迁移 0023 `notes.cover_key`+`service/img/cover.py`(LLM 单发出「画什么」画面描述,降级=标题本身;`generate_cover_for_note` 三件套闸→to_thread 生图→store_media→set_cover,失败只留日志)+管线钩子挂 `_finish` 后(三条笔记创建路全收口于唯一创建点,sha 去重短路不重触发;tests/conftest autouse 关生图防测试烧真钱)。**前端**:书架 `.book-cover` 叠封面图层(object-fit cover)+题签/foot 照常叠图(foot 垫墨色纱)+真封面隐藏 id 取模书脊色条(打样目检:随机色贴画面不搭);无 cover_key 零改动降级。**存量回填** `scripts/backfill_covers.py`(幂等可续跑,单篇失败不拦全库)。巡检加书架封面断言,识图智能体双盲验画风打样+书架目检 | 775 |
| 2026-11-29 | CI 首跑红→绿（bf16 容差+门同步） | 25 提交推送后 CI 首跑（含 Qwen3 换装）一真失败+一门 stale：①`test_e2e.py::test_markdown_to_chunks_to_embeddings` 范数断言 `<1e-3` 撞 bf16 舍入——CI CPU 实测偏差 **1.7e-3**，本地 GPU 恰好 <1e-3 所以全量跑绿才漏过；换装批把 test_embed 两处放宽到 5e-3 时**漏了这处**（多处断言改一处漏一处的现行犯，全库 grep 复核后确认仅此一处）→同口径 5e-3。②ci.yml grep 门 `^760` vs 实际 762——b0dcdf1 +2 测时未同步「双处同步」规矩再犯（doc_lint 盲点）→762 双处同步 | 762 |
| 2026-11-29 | 生图去水印（watermark=False） | 主人:「改成生图不带水印」。文档站 SPA 抓不到正文→官方 GitHub `OpenSenseNova/SenseNova-Skills` 实锤:T2I `build_payload` 恒带 `"watermark": False`(SKILL.md 注明**无水印免费公测将来可能收费**);`service/img/client.py` payload+测试断言钉住。**识图智能体双盲验**:旧图(未传参)右下角「日日新/sensenova」半透明水印实锤(~60% 不透明+投影)/新图(生产 generate_image,4.9MB/23.9s)四角放大+高通滤波**零水印**;后端已重启新代码(杀 spawn 孤儿子进程攥继承 socket 的新坑详见交付块) | 762 |
| 2026-11-29 | 笔记页公式渲染 | 主人现场:「这篇笔记里面为什么会有 $$ 这类的字符?是未渲染出来吗」(note 12539 单摆原理)。取证:`backend/notes_out/2026-11-28-单摆原理.md` 存在=**「存为笔记」链路产物**,AI 答案里的 `$$F=-mg\sin\theta$$` 原样进了笔记,DB doc 无损坏。根因=NoteView 的渲染器 **section.ts 只 escapeHtml 不认公式**(定位是「自然语言+裸代码+裸图」启发式,从来没接 KaTeX;markdown.ts/问答侧早支持)。修三处:①段落 `flush()` 每行原文级 `splitMath`→占位→转义/行内md/引用→`restoreMath` 还原;②**独立成行 `$$…$$`** 出居中 `.math-block`;③**列表项**同样接公式(真机二跑才补:残留 2 处字面 $ 在 `<li>` 里)。占位保护是命门——`\frac/\sqrt` 反斜杠与公式内 `[1] ** |` 必须先切出再转义。真机 note 12539:**14 个公式全渲染、正文残留 `$` 归零**;截图目检标准排版。纯前端零基线变动 | 760 |
| 2026-11-29 | 笔记正文重复渲染修复 | 主人现场:「导入的 md 笔记有重复内容,二下面讲了一遍 2.1 里又重复描述」。取证三层:**doc 里只有一份**(`训练模型`=1/`构建 Harness`=1)、**chunk 里只有一份**(子块+父块是 small-to-big 正常设计)——**纯前端 bug**。根因=`NoteView.vue` 正文区 `v-for="entry in toc"` 误用目录数组,而 toc 为了目录完整性把一个父块按路径段展开成多条(「三、Harness」+「3.1 两种…」=**同一父块的两条**),导致同段正文渲染两遍、还产生两个同 id 的 `sec-{chunk_id}` 锚点。修=正文改按**父块**走(`contentSections`,每块一次)+标题按**路径前缀去重前向发射**(「三」首现时作为 h2 出一次,3.2/3.3 只出各自 h3,document outline 不乱也不丢父级);路径裁剪逻辑抽 `headingSegments()` 单一真源供目录与正文共用。验证:逻辑探针 10/10 + **Playwright 真机**(note 12997 全部 h2 均 1x/「三、Harness」1 次/3.1 正文 1 次)+ 截图目检 | 760 |
| 2026-11-29 | 生图模型（设置+问答+存笔记） | 主人:「设置里加一项生图模型,给 LLM 生图,这样笔记和问答都可以生图了」——三方向拍板:**OpenAI 兼容 images API / ```img 围栏触发 / 存笔记时携带**(organizer 不主动生图,成本可控)。①设置链路:迁移 0022 三件套 `img_base_url/img_api_key/img_model`(与 llm_* 同构;`resolve_img_config` **三项配齐才开**=按张计费防半配置烧钱;key 只回掩码);设置页「模型服务」卡下三行+.env.example IMG_* 兜底。②生图服务:`service/img/client.py`(urllib 与 LLMClient 同栈;b64_json/url 双形态;HTTP/网络错误统一 `ImageGenError` 带可读原因)+`materialize.py`(落库前扫 ```img 围栏→to_thread 调 API→`store_media`→围栏**原位换** `![alt](/api/media/{64hex})`;未配置/失败/**上限 2 张**三路降级为引用行——答案永不因生图失败而失败,无围栏时连设置都不读);FORMAT_GUIDE 加烧钱闸(**仅用户明确要图才出围栏,每轮最多 1 张,不主动配图**);问答两端点接线,流式每张图前发 status「正在生成图片(1/1)…」。③渲染+存笔记:markdown.ts renderInline 加图片分支(**src 白名单**只认 `/api/media/{64hex}` 与 `data:image/*`,外链/伪协议退字面文本防模型注入;独立图片行不套 `<p>`);md_parser **两处** resolver 识别 media URL 直接复用 key(**零二次下载/零二次生图费用**);summarizer+organizer 保留规则点名图片行原样保留;NoteView/灯箱/noteExport 零改动天然复用。探针 **13/13**(白名单/注入/表格/共存) | 760 |
| 2026-11-29 | 优化审计·治理批 | 裸 `except Exception` 全库清点 53 处 → 真裸集 8 处逐一补豁免理由(noqa: BLE001 统一格式:healthz 探活口径/短链 best-effort/单帧跳过留痕/流式通用文案不外泄内部细节);SessionSidebar fetch 补 AGENTS §9 登记豁免(fetch+blob 鉴权头搬 api/ 封装收益为零);eval/runs 两类产物口径写清(**带日期审计实录不可再生不删**,README「随便删」危险建议修正);make_review_sheet.py 按其自述「一次性用完即删」删除 | 743 |
| 2026-11-29 | 优化审计·结构批(qa.py 拆分) | 审计 P0 收口:api/qa.py 1316→**763 行**,约 553 行编排段(准备/决策树/联网兜底/持久化)迁 `service/qa/chat.py`(478 行),库内回答机制+`_sse` 迁 `stream.py`(120 行);API 层只留路由+Pydantic 契约模型+命中图回传;`ChatRequest`/`RetrieveCallable` 经 TYPE_CHECKING 引用零环;内联 SQL×2 下沉 NotesRepo(`count_by_status_for_source` 重导三态判据/`get_source_files_for_notes` 命中图回传)——repo 层「不裸用 session 拼 SQL」纪律归位;测试仅 monkeypatch 补丁点随迁(qa_module→chat_module,语义不变) | 743 |
| 2026-11-29 | 优化审计·快赢批 | deps.py 收编两组逐字副本:get_llm_client(qa/persona 共用同一函数对象,overrides 一处两处生效)+body_size_guard 工厂(**lambda 现读模块常量**保测试 monkeypatch 可达,直接传 int 会冻进闭包——首跑真踩);llm/jsonout.py 提 parse_json_object 单一真源(g2/organizer `_extract_json` 15 行逐字副本;报错文案是降级留痕,统一为半角冒号);media.video_frame_resolver 参数化收编**已漂移副本**(keep_external 开关:pipeline 外链图不落地/organizer 保留 src——85% 相似各自演化是 copy-drift 现行犯);async 阻塞整读×3 改 to_thread(upload 大文件读+落盘/pipeline 读,md 导入顺手消灭双读) | 743 |
| 2026-11-29 | 嵌入模型换装 Qwen3-Embedding-0.6B | 主人导入全英文 README 后中文召回不了(12540)。联网调研:Qwen3-Embedding MTEB 多语言 0.6B=70.58 碾压 bge-m3≈59,但 C-MTEB 中文子集 bge-zh 仍领先→**用自己的语料实测拍板**:三模型 spike(1752 子块+22 查询,本地 GPU)Qwen3 中文 R@5 52.6→**63.2%**、MRR@10 0.284→**0.531**、跨语言(中文问英文笔记)33.3→**100%**、耗时 52→**25s**;bge-m3 中文倒退出局;翻译方案由调研否决(术语风险+烧 token,多语言嵌入为主路)。换装单模型零架构改动:.env/.env.example 路径(主人授权)+EMBEDDING_MODEL 改路径派生(embeddings 主键 (chunk_id,model) 多模型共存,检索按 model 过滤;旧 bge 1452 行向量与 3.5GB 权重已按 ADR 0012 删除,不是「留库不参与检索」)+embed_query 指令感知(ST prompts 有 query→prompt_name,否则退回 bge 字符串前缀)+480/512 切块纪律不动(消融校准过)+回填 1752 子块 31s+ci.yml 换模型+范数容差 1e-3→5e-3(Qwen3 bf16,生产向量本就 HALFVEC fp16)。生产链路 ablation 63.2% 与 spike 一致;活体中文问英文笔记 TOP1 命中(188ms) | 743 |
| 2026-11-28 | 拖书拖影去字 | 主人现场:「被拉过来的书本不要显示文字会更好看」——书架 dragstart 自绘拖影原带竖排书名题签。改=不写 textContent,拖影只留空白小书卡(书脊色+纸面渐变+倾斜);CSS 题签排版六项死样式(padding/font/color/line-height/text-align/overflow)一并清;列表卡与书架书两入口共用一个 onDragStart 一次全生效;探针实拍 textContent 空串 | 743 |
| 2026-11-28 | 存笔记等待补加载反馈 | 主人现场:点「存为笔记」到「涉及 X 个主题」出现前零反馈(planningNote 只挡重入,模板无渲染),执行段(选完方案→成文,更长)也只有按钮变灰。修=复用思考中 thinking-strip 习语,一处渲染两状态(正在提炼可整理的主题…/正在生成笔记…),aria-live 同款;纯模板 6 行零新样式 | 743 |
| 2026-11-28 | 流式中途断流带真实原因上抛 | 自制网关 429 诊断(池限流,日志 §6)收口可诊断性:LLM 网络层异常在 client.chat_stream 统一包装成 LLMError 子类带原因上抛(开流连接失败/读流中断 IncompleteRead/读超时「X 秒无新增数据」——此前裸抛 OSError,agent 的 except LLMError 接不住,SSE 端点只报通用兜底「流式回答中断,请重试」,真实原因全吞);agent 流式已放行增量后失败改重抛不回落(回落=决策树重播一份新答案接在已放行文本后=重复正文事故),零增量回落语义不变;+7 测,双库 743 同口径 | 743 |
| 2026-11-28 | 理科交互演示:```demo 围栏+沙箱+笔记导出 | 主人拍板:问任何理科模型/实验/数学内容都能生成交互演示(宽域,不止经典实验),导出笔记里同样可交互。联网调研(Claude Artifacts 沙箱/MicroSims arXiv 2511.19864/OSP 主提示词)三方收敛=单文件自包含 vanilla HTML 进沙箱;配方=iframe sandbox「allow-scripts 刻意不给 same-origin」(不透明源,模型代码出不了沙箱)+srcdoc 注入 CSP(default-src 'none' 网络全禁)+postMessage 单向高度通道(父页按 event.source 对号入座,伪造消息被 liveFrames 拒);FORMAT_GUIDE 宽域正触发(物理/数学/化学/生物…凡动态过程/调参/空间结构)+OSP 实战硬约束(零外部资源/播放暂停重置/高≤450px/科学规律红线/禁 alert);summarizer+organizer 两处点名 demo 围栏整块保留;新增 noteExport.ts 笔记导出=自包含 HTML(渲染完 DOM 快照零重复,图片 data URI,demo srcdoc 原样复生,KaTeX/宋体 CDN 离线优雅退化);探针 **14/14** 全绿(帧内交互/高度协议/CSP 拦 fetch/不透明源禁 parent+localStorage/截断与非 HTML 双退化/**```html 完整文档自动提升为沙箱+片段保持代码块**/导出四要素);活体冒烟 2/2 达标(小孔成像+二次函数,六项自包含检查全绿;首跑模型写 ```html 不守围栏名→prompt 收紧+渲染端自动提升双修);vue-tsc+build 绿 | 736 |
| 2026-11-28 | 输出上限按模型上限+对话帧+钉底 | 主人两令:①「不要默认固定,按模型上限来」——设置页 llm_max_output_tokens 优先(resolve_llm_budgets 接入问答,_ChatRound 新字段),没配走模型上限级兜底 131072(organizer 同口径,网关自行 clamp);消费点 5 处全接(流式决策树/answer/answer_web/run_agent/run_agent_iter,agent 签名加参数默认不破测试),DEFAULT_MAX_TOKENS=131072 仅测试兜底;②「打开会话停在顶部要自己滚+加对话帧」——根因=渲染器异步撑高列表而 scrollBottom 只在渲染前调一次→渲染器 await 完+双 rAF 各钉一次(9315=9315 实测);对话帧=右缘轮次导航轨(每提问一帧点,hover 显示问题/点击跳该轮/当前轮朱砂高亮/两轮以下不出现),零新依赖;八套探针 75 项全绿;⚠️后端需重启 | 733 |
| 2026-11-28 | SVG 截断:输出预算 3000→8000+截断角标 | 主人现场:「AI 画图没渲染成图」——取证=```svg 围栏内容在 `<text x="12` 戛然而止,**连闭合围栏都没有**(答案 1971 字符,输出 token 耗尽被腰斩,reasoning 也烧预算);过不了 looksLikeSvg 的 endsWith 检查→**静默**显示代码块。修两层:①生成层 DEFAULT_MAX_TOKENS 3000→8000(单一真源,agent 三处+非流式两处+流式决策树 qa.py 消硬编码共用;现场=推理 reasoning+千字正文+SVG 标签碎片化 3000 不够);②渲染层 svg.ts 三态分类(完整→渲染/截断→专属角标「SVG 没有生成完整,按代码显示」/其他不碰),半张图不上屏也不静默。svg_trunc_probe 5/5;⚠️后端改动需重启生效 | 733 |
| 2026-11-28 | 流程图形态重设计:A+B 混用 | 主人否决调尺寸要换形态,上网调研(Napkin AI 多风格/draw.io rough/mermaid v11 handDrawn)后建设计稿试验台(design-lab.html,4 方向真渲染比稿)→ 主人拍板 **A+B 按形状混用**:线性单链→稿件步骤条(纯 HTML,朱砂序号章+墨线主轴+朱砂收束卡,零画布永不塌),分支/菱形→宣纸墨稿(rough.js 重描 Graphviz 几何,手绘双线框+宋体+朱砂起止+黛青菱形);形状判定=parseLinearFlow(边数=节点-1+出入度≤1+连通单链);墨稿三坑(根 transform 丢=裁空白/rc 不自动插入/出入度要分开算)全部规避;roughjs 懒加载;六套探针 53 项全绿 | 725 |
| 2026-11-28 | 帧筛选判定升级:硬规则+跨帧记忆+双哈希去重 | 主人现场:12148 21 帧里 10 张无用(同图×5/B-roll×3/遮挡/涂花版)。识图智能体逐张标注 10/11 后定方案:判定 prompt 三硬规则(装饰动画/遮挡/字幕不算内容——堵住 v28「讲解动画有图形结构就 high」的口子)+跨帧记忆(已保留帧清单带画面文字摘要逐帧进判定,第 2 轮加「同软件不同操作状态不算重复」修规则 c 误杀)+双哈希兜底(dHash+pHash+描述词面三信号同中才算重复,防同 UI 布局假阳性);**评估①杀漏 8/10+真实误杀≈1(21 帧两轮迭代)**;评估②误杀率与评估③端到端见交付块 | 733 |
| 2026-11-28 | 视频整理失败不入库+帧全灭可定性 | ComfyUI p03 烂笔记定性：LLM 网络窗口(10061,代理指向死端口)下转写校正/帧 VLM/organizer 三层全降级=裸转写一墙入库，且 video_log 照打「AI 整理完成」误导；主人拍板**视频整理失败=导入失败不入库**(note 行尚未创建,干净失败;普通文件保持原文入库——文件本身可读)、断点续跑对视频不再跳 organizer(旧 G2 行不存重写 blocks)、Phase 3 失败补 video_log ❌、帧四去向计数 FrameStats(kept/dropped/failed/timed_out)全灭告警区分「提取失败(该重导)」vs「判定无关(属正常)」；错字笔记 retrieval 实伤实锤(问 comfyui 召不回自己) | 730 |
| 2026-11-27 | Graphviz 图三处体验收口 | 主人换引擎后第一眼三问题：①图占满屏 —— `normalizeSvg` 把 `width="335pt"` 删了导致 viewBox 被 `width:100%` 放大 2.27 倍 → 改 pt→px 保固有尺寸(1pt=4/3px)+只用 max-width；字号 14pt→11pt(字形高 25→20px，与正文齐平)；②灯箱看不见图 —— `cloneNode` 带走内联 transform → clone 后清掉；③无交互 —— markmap 自带 zoom/pan 而 Graphviz 是静态 SVG → 补滚轮缩放/拖动平移/双击复位；**双击踩两坑**：setPointerCapture 后原生 dblclick 收不到(改 pointerup 自计时)、click 立刻开灯箱导致第二次点击落灯箱上(改延迟 340ms 开灯箱)；fix3_probe 10/10；**补**：外框盒 `width:fit-content`（图 519px 而盒子铺满 1090px，右侧空 571px）→ 1090→537px | 725 |
| 2026-11-27 | flowchart 改道 Graphviz WASM | mermaid 三修不成（同内容在主人机器坏、我这一直正常；30 次冷启动/流式原文/并发/DPR/视口/htmlLabels/elk+dagre 全复现不出）→ **换引擎**：`@viz-js/viz` 布局在 WASM 内算、不读浏览器测量，实测连渲 5 次尺寸完全一致（gzip 468KB 懒加载）；代价=WASM 无中文字体度量表，中英混排算窄 18% → 自估字宽写入节点 width 后零溢出；mermaid 保留为回退（时序图/饼图等照旧）。**顺手修 db31916 真退化**：判据只认 `.node` 致时序图/饼图 100% 误降级，且「最宽 ≥36px」门槛差 2px 全量误伤 → 选择器覆盖各图型 + 只留高度阈值 | 725 |
| 2026-11-27 | 思维导图只画根+分支 | 主人现场:42 行 CI 导图网页只画 9 个节点(VSCode 正常)。**根因坐实**:`@markmap/parse` 自动套一层空壳根,`foldLevel: 2` 实际只展开到分支层,33 个叶子全藏。改为不设 foldLevel(全展开)+ 高度自适应 `getBBox` 钳 [320,720](420px 固定高会把 15px 字压到 10px)+ prompt 补「节点文字照常写中文标点」;探针 10/10,灵敏度=加回 foldLevel 即四项转红 | 725 |
| 2026-11-27 | mermaid 塌图·第二版（旧判据被打穿） | 主人第一批后又两次看到空白框 → 第一版判据（bbox/画布面积）**漏判**：viewBox 撑大 12 倍时节点已 48→4px，比例仍算 0.94 判 ok（用户坐标比例骗人）。改「**屏幕像素**口径」（节点渲染高 <12px 即坏，正常 45-48px 塌陷 ~4px）+ **按内容重新声明画布** `fitSvgToContent`（viewBox/width/height 一律拉回内容 bbox，内容永远填满框，正常图近似恒等）+ 三态判定 ok/bad/unknown（视图被 keep-alive 藏着时量不到像素，放行并等可见再判）。final_probe 4/4（撑大→救回 48px 不降级）、sanity_probe 12/12、真实会话无降级 | 725 |
| 2026-11-27 | mermaid 图塌成小点（第一版） | 主人现场：flowchart 渲染成 1746×883 空白大框、内容缩成 22×7 小点。**根因未坐实**（30 次冷启动 + 流式原文全绿）→ 打「坏图不许上屏」：自洽校验 + 等字体就绪（≤2.5s）+ 坏图重试 + 降级回代码块带角标。**该判据后被实测打穿，见上一行** | 725 |
| 2026-11-27 | 挂账③slash 弹层样式副本归一 | SlashMenu/NotePicker/QaView 三处逐字相同的 scoped 副本归一到全局 styles.css（slash 五族 + np-cancel）；删 `.slash-menu--picker` 死类（z-index 与全局逐字重复）；真机等价网 11/11 PASS（计算样式逐项一致） | 725 |
| 2026-11-27 | 挂账②used_web 时点语义收口 | SSE meta 事件移除 used_web（agent 模式下 meta 时点真值结构性未知恒 False、决策树模式是预检时点值——同一字段两种语义且前端零消费）；唯一真源=终值（非流式 ChatResponse.used_web 照旧，流式看 done 的 citations 带 url）；api.md v44；补流式「agent 回落+联网」API 级测试（原批欠账） | 725 |
| 2026-11-27 | 挂账①HTML附件 text="" 修复 | 三个根因坐实并修：未闭合 `<head>`（skip 卡死吞正文）+ 正文裹 `<template>` → **首轮空结果自动回退粗提取**（skip 集去 head/template/title 重喂+警告留痕）；UTF-16LE+BOM（Word 另存常见）在 utf-8/gb18030 下不报错只出 NUL 乱码 → `_decode` 先认 BOM。已知限制：未闭合 `<style>` 中段的部分丢失仍存在（粗提取保留 style 防 CSS 混正文） | 724 |
| 2026-11-27 | ruff 清债 + CI 第五道门 | 存量 144 错全修（含 F821 隐性雷：summarizer 用 LLMClient 没 import）+ 63 文件 format 重排 + CI/pre-commit 装 ruff 闸；**prompt 字节等价用 AST 探针证明**（66 文件 vs HEAD 非 docstring 字符串常量全等，唯二差异是 UP012/UP037 自动修）；organizer.py E501 单文件豁免（prompt 三引号内中文超宽，折行=改 prompt 字节） | 720 |
| 2026-11-27 | 模型↔迁移漂移修复 + CI 第四道门 | `alembic check` 对活库查出两处漂移（`jobs_dedupe_uq` 模型停在 0008 之前的老定义 → 下条 autogenerate 会把多用户互相去重装回来；迁移 0019 裸 SQL 建的 `notes_archived_at_idx` 没进模型 → 会被顺手 drop）→ 对齐两处模型 + CI 装 `alembic check` 闸（upgrade head 只证明迁移能执行，证明不了 schema 与模型一致） | 720 |
| 2026-11-27 | CI 两次实跑闭环 | 首跑挂 cwd（`working-directory: backend`）；二跑挂 36 个「靠开发库残留数据才绿」（真 api_key / 未推进的 identity 序列 / 86 条自答记录）→ 夹具自带假 key + 自造 31 组消息 + `setval` 修序列；**空库全量 = CI 同口径，成了硬规矩**（AGENTS §7.1） | 720 |
| 2026-11-26 | C4 前缀约定+CI 落地+黑话词典 | video_keep 白名单改 `video_` 前缀自动保留（忘加白被 G0 静默丢从机制根除）；GitHub Actions 三道门（pytest+doc_lint+vue-tsc，基线 grep 强制）；docs/glossary.md 入库 | 715 |
| 2026-11-26 | 抖音预览去黑块（v43） | 抖音不再复用 B站 iframe 的 16:9 黑底容器：无封面→69px 纸面提示条、有封面→9:16 竖版海报卡；封面转存 media 内容寻址（抖音签名链两周过期）；`cover_cb` 早于视频下载回调 | 720 |
| 2026-11-26 | 画像页收成一屏（v42） | 三块并排+两清单折叠+两栏等高各自内滚、整页零滚动（1440/1280/1100 实测 0px）；`self_answered` 改 `{total,items}`，页面不再把 len 当总数（显示 30 而真实 86） | 714 |
| 2026-11-26 | 画像页 v41（左右布局+八块统计） | 章程页扩成「我的画像」：左栏五项事实可原地编辑（迁移 0021 补存），右栏八块真实统计（互斥三分口径）+ 两阶段主题打标写 notes.tags，api.md v41 | 713 |
| 2026-11-26 | 问卷事实化+昵称问答称呼 | 旧问卷偏好题→六事实题（昵称/年龄段/性别/学历/状态/为什么用），偏好由 LLM 推导；迁移 0020 昵称注入问答 system prompt，api.md v40 | 704 |
| 2026-11-26 | 书架布局五连修 | 翻页钉底+宽度固定+书封按视口高自适应（纯 CSS） | 702 |
| 2026-11-26 | 个人中心整页下线 | v38 收缩到两项 → v39 删页删端点；端点 35→34，api.md v39 | 702 |
| 2026-11-25 | 纸篓软删除落地 | archived_at+30 天 cron 清理+restore/purge 只认 archived，api.md v37 | 708 |
| 2026-11-25 | 会话重命名 PATCH | api.md v36，不刷 updated_at 位次不动；CORS 补 PATCH | 699 |
| 2026-11-25 | UI 体验补齐 | markmap 思维导图/灯箱拖拽/侧栏 248px/确认框统一 | 696 |
| 2026-11-24 | 审查报告 B/C 级落地 | B3 上传魔数判头+B5 CORS 收紧+C1 决策树抽共享+C2 拆组件 | 696 |
| 2026-11-24 | 审查报告 B/C 级裁决 | B1 登录限流/B2 media 鉴权/B4 jwt_secret descope（毕设不公网部署，部署前必须重启，见 `docs/deployment-checklist.md`） | 683 |
| 2026-11-23 | 审查报告 A 级修复 | MAX_MEDIA_BYTES 真闸+llm client docstring 对齐 | 683 |
| 2026-11-23 | 联网搜索两级链 | Tavily 任何失败自动降级 DeepSeek Search，降级留痕 | 680 |
| 2026-11-23 | 负例集创建批 | 负例 8→25 条，preflight v2 三段式 | 668 |

测试基线 **804 passed**（+1 xfailed）。每批完整交付说明 → `backend/delivery/`（2026-11 月见 `2026-11.md`）；更早基线轨迹见该文件交付块。

**backlog #1/#3/#6 全部落地(2026-11-19 深夜续)**：#3 渲染回归探针 35 断言(探针当天抓出 `looksLikeCode` 把 `**粗体**` 开头段落吞成代码的真缺陷,400 父块对拍只 4 处变化全是修复)+ g2_eval 视觉通道修复(9 条 G0 假缺口)+ #6 帧选择评测(16 条题集,首跑 5 FAIL 全对应主人裁决)+ #1 驳回样本筛选工具(发现一个三方标注分歧待裁决)

### 已完成模块

| 模块 | 路径 | 状态 |
|---|---|---|
| **G0 解析** | `app/service/parse/` | ✅ 8 格式(.csv v14 起) + txt 直通；35 样本 smoke 通过 |
| **数据模型** | `app/models/`、`alembic/versions/` | ✅ **12 表**（sources/notes/chunks/embeddings/review_runs/jobs/users/app_settings/qa_sessions/qa_messages/qa_digests/**projects**）+ `halfvec(1024)` + HNSW + trgm GIN；迁移已到 **0024**（2026-11-30 对码修正：本行原写「6 表」「0002_*」是初始模型期旧数）|
| **切块** | `app/service/chunk/` | ✅ 同节内合并；真实笔记 in_range 64%–100% |
| **向量化** | `app/service/embed/` | ✅ Qwen3-Embedding-0.6B（1024 维多语言，2026-11-29 换装；旧 bge 1452 行向量与 3.5GB 权重已删，检索按 model 过滤）；torch 2.14.1+cu126，1752 子块 25s |
| **G1 价值闸** | `app/service/gate/g1.py` | ✅ 真实样本**误拒率 0/15 = 0.0%** |
| **G2 归属闸** | `app/service/gate/g2.py` | ✅ H-批2 + 线 J 政策修正；eval 系统用（pipeline 改用 organizer，见下） |
| **AI 笔记整理（v21）** | `app/service/rewrite/organizer.py` + `pipeline.py` | ✅ 替代 G2+outline：LLM 读 note-format.md 契约重写 markdown（补标题/去噪/组织结构）；无可整理→不入库；LLM 异常→降级原文入库；没配 key 不允许上传；**organizer 重写后首 H1 回写 notes.title(`_title` 去编号),不再卡在原文派生值——修视频导入用平台文案当标题的 blob(4986 已修)**；**预算自适应(v22):去掉过时硬编码(PROMPT_TOKEN_BUDGET=6000/llm_max_output_tokens=8192)→ app_settings 加 llm_context_tokens/llm_max_output_tokens(用户填,没填默认全文喂不截断+131072 输出兜底),修长视频/长文档导入正文被截到几千字** |
| **导入状态机** | `app/service/imports/pipeline.py` | ✅ I-批1；端到端实测，父块无向量已核对 |
| **arq worker + 上传 API** | `app/worker/`、`app/api/upload.py` | ✅ I-批2；新建 201 / dedupe 200 / 轮询可用 |
| **混合检索 + RRF** | `app/repo/search.py`、`app/service/retrieve/` | ✅ 线 K；真实 query 双路命中，RRF 与公式吻合 |
| **查询 / 检索 API** | `app/repo/library.py`、`app/api/library.py` | ✅ **线 M**；契约 4 接口 + 真实链路自测 |
| **问答服务** | `app/service/qa/`、`app/api/qa.py` | ✅ **线 Q 批1-7**；多轮会话（0003/0004 + llm_content 重放缓存对齐）+ SSE 流式 + 问题改写 + 会话导出 |
| **设置** | `app/models/setting.py`、`app/api/settings.py` | ✅ **线 Q 批8**；app_settings 单行覆盖 .env，热生效；**v22 加 llm_context_tokens/llm_max_output_tokens(per-user 预算,没填走兜底)** |
| **API 端点总览** | `app/main.py` | ✅ 41 个：healthz 1 · 认证 3 · 画像 5（v41：章程 3 + 统计 1 + 主题打标 1）· 上传 3 · 笔记/检索 10（v37 加纸篓 3 个）· 问答/会话/导出 9（v36 加重命名）· 解析 1 · 设置 2 · B站登录 2 · **项目 5（v48/ADR 0011：列表/添加/删除 + 会话选用 + v50 目录浏览）**（数字由 `scripts/doc_lint.py` 守门，2026-11-30 顺带修掉旧分解里问答多数 1 的漂移） |
| **前端** | `frontend/` | ✅ 三页 + 问答（流式）/设置页 + 登录注册 + 书架 + 笔记两栏阅读 |
| **多用户认证** | `app/service/auth/`、`app/api/auth.py`、`app/models/user.py` | ✅ 用户名+scrypt+JWT；`owner_id` 从常量改 token 解出；数据按账号隔离 |
| **Charter 问卷 + 画像** | `app/service/charter/`、`app/api/persona.py` | ✅ 首次登录强制问卷（v40 事实化：六事实题，偏好由 LLM 推导）→ LLM 生成章程 → 存 DB → 导入整理热生效；每用户一份；昵称（迁移 0020）随保存落库，问答 system prompt 注入称呼；**v41 扩成「我的画像」页**：左栏五项事实可原地编辑（迁移 0021 补存），右栏系统统计（纯只读现算）+ 主题打标写 `notes.tags` |
| **标题结构整理** | `app/service/rewrite/` | ✅ 导入时 LLM 出语义标题、代码算编号；超长文档分段；**需非推理模型** |
| **存量回填（线 R）** | `app/service/rewrite/backfill.py`、`scripts/backfill_outline.py` | ✅ 历史 15 篇全部收口（11 rewritten + 4 该跳），与导入同构、幂等闭环 |
| **会话优先前端** | `frontend/` | ✅ 导入/检索并入对话（/导入 文件选择器+拖放、/检索 引用选择器）；删 /import /search 路由页；导航只剩 笔记库/问答/设置 |
| **引用笔记** | `app/api/qa.py note_ids`、`<referenced_notes>` | ✅ 引用=告诉 AI「在问什么」，检索照跑找关联；[引n]/[n] 双标注 |
| **[NO_KB] 兜底** | `answerer.py` + `qa.py` | ✅ KB 答不了不再拒答：联网二次回答或 AI 自身知识（带标注）；防瞎编纪律保留 |
| **切块·代码超限修复** | `app/service/chunk/chunker.py` | ✅ 超硬上限(480 tok)的函数体按行切分(`code_part` 编号),不再被 bge 静默截断;15 篇语料超限 0,20 query 期望路径失配 0 |
| **parse_status=pending** | `0009` 迁移 + 上传/流水线创建点 | ✅ 上传到 G0 之间的窗口不再伪装 `error`;CHECK 加枚举,dev 库已应用,往返验证 |
| **mermaid 截断根因 #2** | `frontend/src/utils/mermaid.ts` | ✅ v12 给顶点标签钳 max-width≈120px + fastdom 异步竞态;`wrappingWidth:500` 修复,主人真实会话 10 标签零裁切(d9ba566) |
| **笔记自编辑** | `app/service/notes_edit.py` + `PUT /api/notes/{id}` + NoteView 编辑模式 | ✅ 标题/markdown 编辑;内容编辑重建切块+向量(同事务);不跑 LLM、回填不覆写;图片块禁改正文;GET 详情 markdown 改 doc 现场序列化 |
| **markdown 死列删除(0010)** | `alembic/versions/0010_*` | ✅ 从未生成过、全表 null,主人拍板删;dev 库已应用+往返验证;API 字段(doc 现场序列化)不受影响 |
| **启动预热嵌入模型** | `app/main.py` + `EMBED_WARMUP_ON_STARTUP` | ✅ 后台线程启动即加载嵌入模型(现 Qwen3),消除重启后第一问 3~8s 冷启动;真机实证自动加载;测试用例显式关掉 |
| **图片视觉理解(ADR 0006)** | `app/service/parse/vision.py` + `parse_file(client=)` + qa.py `_load_hit_images` | ✅ 导入时视觉模型转写 Markdown 进流水线(降级 no_text_expected);问答命中图片来源笔记回传原图(≤2 张),流式 meta 加 `images_attached`;e2e 全通:识别→G1/G2 accept→检索→看着答 |
| **NoteView mermaid** | `frontend/src/views/NoteView.vue` | ✅ 阅读页 mermaid 代码块渲染成图(mermaid 感知启发式 + renderMermaidIn,失败退化代码块);截图实证 |
| ~~worker LLM 配置统一~~ | — | ✅ 核实早已实现(import_file/summarize 都走 resolve_llm_config),悬账销账 |
| **笔记删除** | `DELETE /api/notes/{id}` + `NotesRepo.delete_active` + 书架/详情删除入口 | ✅ 真删除:chunks/embeddings DB 级联清(ON DELETE CASCADE,实测孤儿向量/切块=0);孤儿 source 连行带 blob 删(1:N 防护);确认弹窗;7 测试;**书架删除乐观移除(API 成功后本地 filter+total-1,不重 load,瞬时生效不闪);LibraryView keep-alive 加 onActivated 兜底(详情页删完跳回不再 stale)** |
| **CSV 导入** | `app/service/parse/csv_parser.py` + PARSERS | ✅ 整篇表格、首行表头、分隔符嗅探(逗号/分号/制表符/竖线)、GB18030 兼容、>200 行分表;9 测试;xlsx 提示话术成真 |
| **评测候选自动归档(C 路线)** | `app/service/eval_capture.py` + pipeline 接线 | ✅ 真实导入(非 dedupe)完成→原文件副本进 `eval/inputs/candidates/`(gitignore)+登记 `eval/inputs/candidates_log.csv`;best-effort 不影响导入;`EVAL_CAPTURE_ENABLED` 开关;主人复核后挪 samples 转正 |
| **bootstrap 置信区间(D 路线)** | `eval/scripts/bootstrap.py` + `ci_ok_*.md` | ✅ **比例类指标一律 Clopper-Pearson 精确区间**（误拒率/误丢率/话题召回率/判定准确率/Recall@k）；macro-F1、MRR 仍用 B=2000/seed=42 百分位 bootstrap。**2026-11-19 修**：百分位法在零事件时报 `[0%,0%]`（宣称「必然是 0」，不成立）、全事件顶 `[100%,100%]`——统一改 CP 后 0/47 → `[0%,7.5%]`、35/35 → `[85%,100%]`；新增 `--ok-only` 与 metrics.py 同口径；15 测试（4 条验过「退回旧行为即 FAIL」） |
| **边界测试批** | `tests/service/parse/test_edge_cases.py` 等 | ✅ 混合 PDF 阈值行为/容器内嵌套图往返(**抓到并修复 2 个真 bug**)/CSV RFC4180/media 孤儿语义钉住/dedupe×附件语义钉住 |
| **含图笔记可编辑** | `notes_edit` 位置标记往返 + `PUT /api/notes/{id}` 解除 400 | ✅ 图片经 `![alt](baleen-image:N)` 往返,保存按 N 重关联原节点;删标记=删图;旧 400 分支移除 |
| **md 带图片导入** | `parse/md_parser.py` + `service/media.py` + `POST /api/sources attachments` + `GET /api/media/{key}` | ✅ 图片按相对路径随主文件上传→内容寻址存 `storage/media/`;doc 只留 `media` key;缺文件退 alt 并警告;外链不抓;暂存改每上传一目录(worker 清理兼容) |
| **扫描件 PDF 视觉识别** | `vision.parse_scanned_pdf` + `parse_pdf(client=)` | ✅ 无文本层 PDF 逐页 150dpi 栅格化→视觉转写;单页失败跳过留痕、全失败降级;30 页上限明说;有文本层 PDF 不烧视觉;e2e 中文两页全通(G1/G2 accept,标题正确)| 
| **SVG 插图** | `frontend/src/utils/svg.ts` + QaView/NoteView 接入 + prompt 引导 | ✅ ```svg 代码块沙箱 iframe 渲染(sandbox 无 allow-* + CSP default-src 'none',零依赖);DOMParser 预量高;失败退化代码块+角标;浏览器截图验证含 script 的 SVG 不执行;存为笔记保留图块 |
| **对话附件（v17→v28）** | `app/api/parse.py` + `service/qa/file_analyzer.py` + `service/parse/html_parser.py` + QaView 📎 | ✅ v28 起 📎 文档类统一走 `POST /api/parse`（复用 G0 不入库，HTML/docx/pdf/pptx/md/csv/txt 一套口径）；正文 > 40000 字符 map-reduce 分层分析（`mode=analyzed`，20 块上限→422）；`attachments[].text` 上限 20000→40000；图片走视觉通道（前端缩 1024px）；挂图不搜网；纯文本模型拒图时去图降级 |
| **冻结分段摘要 digest（v28）** | `app/service/qa/digest.py` + `answerer.py`(`HISTORY_TOKEN_BUDGET`) | ✅ 老对话压成不可变「第二条 system」+ 近窗 append-only，**保前缀缓存**、止静默丢失、砍二次式成本；token > 100K 触发 / 200K 安全网；异步 arq 触发，旧消息不删、前端零改 |
| **问答 agent harness（L1，ADR 0010）** | `app/service/qa/agent.py` + `llm/client.py`(tools 透传) + `api/qa.py`(接线) | ✅ answerer 决策树上翻 tool-call loop：脑选工具（search_kb 换词再搜 / search_web 何时转联网 / 直接答），预算三道闸+出口校验在马具（超了回落决策树，最坏=现状）；**agent 默认开**（主人验收拍板，迁移 0017；false=显式关回旧决策树留作紧急开关/A-B，api.md v32）；`qa_messages.trace` 每步留痕（迁移 0016）；负例两档 8/8 PASS，agent 档判据精细化待主人复核；前缀缓存实测不断（agent 62.4% vs 关 56.7%）；**前端零改动** |
| **会话侧栏布局 + 保留策略（v33）** | `QaView.vue` + `repo/qa.py`(touch/trim) + `api/qa.py`(两条流接线) + 迁移 0018 | ✅ 布局：侧栏外壳 `position:relative` + 内容绝对铺满（`inset:0`）+ 列表 `flex:1;min-height:0;overflow-y:auto`——侧栏不参与行高，两栏**像素级同高各自内滚**，「+ 新对话」固定顶部；不引视口魔数（topbar/页头高度多变 calc 必脆）。保留策略：`qa_sessions.updated_at`（迁移 0018，存量回填 = created_at，老用户零感知）落一条消息即刷、仅查看不刷；列表按最近活跃排（旧会话发一轮上浮顶部）；每用户只留最新 50 个（**新建会话时触发硬删**，消息/摘要 FK CASCADE 连带删，删几个记日志）；前端 404 优雅降级（被裁会话旧标签页发消息→已开新对话+提问还回）。Playwright 探针（60 vs 5 会话页高同为 800px，修复前 2788px）+ 识图智能体三截图双验；**+3 测** |
| **笔记渲染（v18）** | `frontend/src/utils/section.ts` | ✅ 表格/mermaid 重建；引用徽章可点（外链+站内）；文末出处清单；`finish_reason` 截断续写兜底；**格式渲染（2026-11-19）**：父块围栏代码块/列表/粗体/引用（chunker 父块 display 序列化 + 围栏/列表/引用/行内渲染,老笔记行为不变）;插图限宽 640px+点击灯箱;**插图按宽高比自适应（方案 C,主人拍板）**：`utils/figure-layout.ts` 在 img load 后按 naturalWidth/Height 分类——窄图(w/h ≤ 4/3,如 6015 的 1080×1920 竖屏帧)左浮动小图文字环绕,宽图(16:9 视频帧)保持居中限宽 640px,900px 以下回落单栏居中。**渲染回归探针（2026-11-19）**：`scripts/probe_section_render.mjs` 35 条断言钉住 6 个渲染分支+老笔记兼容+XSS 底线（esbuild 打包到 node 跑，与 math 探针同范式）；**探针当天就抓出一个真缺陷**——`looksLikeCode` 的注释规则 `/^\s*(\/\/|\/\*|\*)/` 把**任何以 `*` 开头的行**都判成代码，导致「以粗体开头的段落」整段被吞进 `<pre>`；400 个真实父块对拍，4 个变化全是修复（6096 两段误判代码恢复为正文+粗体），零副作用 |
| **数学公式渲染** | `frontend/src/utils/math.ts` + `markdown.ts` | ✅ KaTeX 行内 `$...$`/块级 `$$...$$`,NoteView/QaView 共用;原文级占位保护(公式里 `[1]`/`**` 不被行内替换吃);pandoc 式启发式防美元价签误判;块级收集不越空行/标题/自闭合行(防吞正文成烂公式报红);20 边界用例探针(`scripts/probe_math_render.mjs`,含 QA 真实消息回归)全过 |
| **B 站视频字幕导入（v20；2026-12-07 废弃删除，v51/ADR 0007）** | `app/service/bilibili.py`（仅剩 URL 工具）+ `POST /api/sources/url` | ⚠️ 已废弃:主人判定 CC/AI 字幕转出的笔记内容不可靠,整条删除——视频导入统一走下一行的 whisper/ASR 深度路。保留 `extract_bvid`/`sanitize_filename`(whisper 路在用);SESSDATA/扫码登录/B 站浏览器兜底属 whisper 路,原样保留 |
| **视频笔记页 + 转写（v22→v26；v43 抖音封面；2026-11-30 换装 Qwen3-ASR）** | `app/service/video_extractor.py` + `asr_bridge.py`/`asr_worker.py`（`.venv-asr` 子进程） + `douyin_extractor.py` + `VideoView.vue` | ✅ 转写异步（API 立即 201，worker 2h 超时，video_stage/progress 进度）；**Qwen3-ASR-0.6B + ForcedAligner-0.6B**（2026-11-30 换装批：faster-whisper turbo 退役删权重;归 CER 5.12% vs turbo 6.98%;独立 venv 子进程桥——qwen-asr 钉死 transformers 4.57.6 且 5.21 加载权重静默全 MISSING;30s×bs4 共载峰值 4150MB/29.8×;时间戳=ForcedAligner 逐字→`build_segments` 句段回映射;cuda/半批/cpu 降级梯;`ASR_*` 设置全留空自动派生）;B 站 yt-dlp 路径；**抖音 Playwright 免 cookie**（系统 Edge 拦截详情接口，用户零配置）；前端进度条（转写阶段按视频时长插值）；**v43 抖音预览去黑块**：无封面→69px 提示条、有封面→9:16 竖版海报卡（抖音是竖屏平台），封面转存 media 内容寻址（原签名链两周过期），`cover_cb` 早于下载回调写库 |
| **视频→笔记升级·真嵌图（v27→v28）** | `video_extractor.py` + `organizer.py` + `pipeline.py` + `worker.py` | ✅ **PySceneDetect 场景抽帧**(threshold=27 HSV)每场景中点 + **dHash 去重**(裁底部25%——字幕逐句变会把同一白板判成多帧,实测距离8→1) + 上限30帧。**DeepSeek-flash 视觉逐字转录**(保留缩进/符号;格式失败用纯描述 prompt 重试)+帧字节 `store_media` **真嵌图** `![alt](baleen-image:N)`。**organizer 视频多模态**:标记不删/不汇总文末/图随章走 + 标记→画面对照表 + 帧图 base64;输出按帧清单还原 image 块。worker 写 `<md>.frames.json` sidecar,pipeline G0 读它还原。**v28 质量修正(主人 22 分钟真实视频反馈)**:① **帧信息密度筛选** `INFO: high|low`——low(表情包/黑屏/纯标题卡/转场/纯人物特写)丢弃**不落盘**,实测 30→22 张,丢的正是挠头表情包/建议收藏爱心/4张纯标题卡;② **标题层级硬约束**——总标题不当章、**10+ 条目清单禁止一条一章**(显式覆盖「3+大主题必须多章」),H1 **17→4~5**、H2 31→17~19、H3 0→31~39,15 热词归组为基础层/连接层/执行层/业务层;③ **图片扎堆规则**——同小节≤2张、连续3+张须分散(改前 6 张连甩在导读,改后各节 1~2 张、图跟内容走);**493 passed**|
| **视频导入白盒日志（v27）** | `pipeline.py` + `worker.py` + `upload.py` + `sources.ts` + `VideoView.vue` | ✅ `GET /api/sources/{id}` 响应新增 `video_log`（提取+整理全程 `{ts,stage,pct}` 数组，非视频导入为 null）；worker `_update_video_stage`/`_fail_video_job` 每次埋点追加（去重守卫：同 stage 只刷新 pct；截断保留最近 50 条）；pipeline G0 后追加「解析完成」、organizer 前后追加「AI 整理笔记中」/「AI 整理完成」（`SourcesRepo.get_parse_meta` 绕 ORM 缓存读最新值，顺带修 `pipeline.py` headings_rewritten 覆盖过时 parse_meta 的隐患）；前端 `.progress-card` 内滚动日志区渲染时间戳+阶段+百分比；复用 2s 轮询+`parse_meta` 持久化，刷新页面日志仍在；**497 passed** |
| **B站扫码登录 SESSDATA（v30）** | `bilibili_login.py` + `bilibili_extractor.py` + `video_extractor.py` + `worker.py` + `api/bilibili.py` + `VideoView.vue` | ✅ 被风控且未配置/过期时**自动弹真浏览器扫码**(hover 登录入口→立即登录→二维码,探针 v4 实测链路)→抓 SESSDATA 落 app_settings(DB 热生效,迁移 0015)→原地重试兜底;视频页手动按钮+状态(uid+上次扫码);`resolve_bilibili_sessdata` DB 优先 .env 回退;红线=SESSDATA 只进 Playwright 上下文不做 HTTP 重放;12 测;**598 passed** |
| **生成式结构图（有依据才生）** | `app/service/rewrite/diagram_basis.py` + `organizer.py` + 设置页 | ✅ 主人 2026-11-19 拍板「全局默认开,但必须有依据,不然怕 AI 乱生图」——**不靠 LLM 自觉**:代码先算结构依据(并列清单:同级标题≥5 个且每节≤600 字;流程阶段:≥3 种顺序词+≥3 个阶段标题),命中才把「必须用到的节点清单(**全部来自原文标题**)」注入 prompt(没命中就完全不提画图),产出后校验节点 ≥50% 能溯源否则**整块摘掉**并在 reasons 留痕;`app_settings.allow_diagrams`(0014,默认 true)+设置页复选框;17 测试(13 判定 + 4 端到端),验过「撤掉校验即 FAIL」。⚠️仅新导入生效,存量笔记不自动变好 |
| **联网搜索两级链（2026-11-23）** | `app/service/qa/websearch.py` + `qa/agent.py`、`api/qa.py`(全部 7 处调用点接线) | ✅ Tavily 主力(免费 1000 次/月)+**DeepSeek Search 兜底**(付费,owner 自己的 llm key 同网关):Tavily 任何失败(HTTP 432 配额/超时/key 失效)自动降级 `POST {base}/v1/tools/search`(探针实测格式;base_url 归一化带与不带 /v1);`results[].summary` 为主内容字段映射到现有 `{title,url,content}`` 口径,answerer/[W n]/web_context **零改动**);**Tavily 成功永远优先=配额恢复后零配置自动回归免费主力**;降级留痕:logger 告警+agent 步骤 result 与流式 status(响应可见处,api.md 不动=契约无变化);非 deepseek LLM 用户(网关不含 deepseek/未配 key)兜底不可用→Tavily 失败直接自答;agent+两处决策树流内路径同享;10 单测+agent 侧 2 测 |
### 测试基线

```
cd backend && uv run pytest -q     →  804 passed, 1 xfailed（2026-12-07 实测;756[生图批]→760[存笔记图片链]→762[prompt 防回归 2]→775[封面批 13:cover 单测 12+管线钩子 1]→780[石头① run_import_async 五 stage 拆分:等价性测试 5 条]→785[石头② organize_note 双模式拆分:模式隔离等价性测试 5 条]→796[转写换装:test_asr 15 条(段构造 8+桥 7)-turbo 断言退役 4]→830[项目目录问答:+34 测]→833[v49 首问带 project_id +3]→837[v50 目录浏览 +4;CI 修复批 +2 闸自证,基线不变]→804[v51 字幕路废弃:删 33 条字幕用例,extract_bvid/sanitize_filename 覆盖保留]);CI 同数——.github/workflows/ci.yml 的 grep 门必须与本行同步升降）
```

基线轨迹：37 → 62 → 77 → 87 → 90 → 109 → 118 → 139（线 M）→ 176（线 Q 批1-8）
→ 183（阶段3/4+工具链）→ 199（多用户）→ 228（标题整理 + 认证/隔离）
→ 247（引用笔记 + [NO_KB] 兜底 + 线 R 回填测试）→ 250（代码超限切分 + parse_status=pending）
→ 263（笔记自编辑:序列化往返 7 + 端点 6）
→ **274**（视觉解析 7 + 问答回传原图 4;2026-11-01）
→ **290**（笔记删除 7 + CSV 解析 9;2026-11-02）
→ **301**（扫描件 PDF 视觉 11;2026-11-02）
→ **320**（md 图片导入 8 + media 端点 2 + 含图编辑改写 2 + 附件上传 3;2026-11-02）
→ **334**（候选归档 7 + 边界测试批 7;2026-11-03）
→ **340**（对话文本附件 6;2026-11-05）
→ **345**（图片附件 3 + 带图优雅降级 2;2026-11-05）
→ **346**（挂图不搜网 1;2026-11-05）
→ **366**（引用重编号/出处清单 11 + finish_reason 2 + 截断续写 7;2026-11-05）
→ **371**（笔记渲染 table/mermaid 修复;2026-11-06）
→ **423**（B站字幕+G2编辑器+whisper;2026-11-12）
→ **434**（whisper 异步化;2026-11-13）
→ **450**（抖音视频支持;2026-11-13）
→ **455**（抖音实战排障:dedupe语义+cookies分级校验;2026-11-14）
→ **460**（抖音免cookie提取+进度条+评级/多章指引;2026-11-14）
→ **461**（faster-whisper 迁移+small 模型+帧间隔自适应;2026-11-14）
→ **467**（个人中心聚合端点 6 测:统计口径/owner 隔离/章程截断/密钥不泄漏;2026-11-14）
→ **468**（导入自动建会话撤回:ADR 0005 阶段3,删 summarizer 导入路径;2026-11-15）
→ **491**（视频→笔记升级:场景抽帧+dHash去重+真嵌图+organizer多模态;2026-11-16）
→ **493**（视频质量修正:帧信息密度筛选+标题层级硬约束+图片扎堆规则;2026-11-16）
→ **497**（视频导入白盒进度日志 video_log:提取+整理全程滚动日志区;2026-11-16）
→ **515**（问答页五连修+📎附件统一后端解析与大文件分层分析;2026-11-17）
→ **532**（冻结分段摘要digest:token触发100K+安全网200K,保前缀缓存止静默丢失;2026-11-17）
→ **538**（复核批六连修:父块 display 序列化 3+帧知识相关性/双候选/零帧警告 2+worker 幂等守卫 1;2026-11-19）
→ **539**（晚间小修:重复帧硬守卫(organizer 复制标记→同 media key 只留第一个) 1;2026-11-19 晚）
→ **541**（dedupe 假阳性修复:删笔记重导被旧 done job 静默跳过→source_created 判据重置重跑,2 条真 DB 回归(撤修复即 FAIL);2026-11-19 深夜）
→ **558**（插图方案 C 按宽高比自适应 + 生成式结构图「有依据才生」闸 17 测;2026-11-19 深夜）
→ **573**（bootstrap 零事件区间退化修复:比例指标统一改 CP 精确区间 15 测;2026-11-19 深夜）
→ **575**（backlog#3 渲染回归探针 35 断言 + g2_eval 视觉通道接线 2 测;2026-11-19 深夜）
→ **585**（backlog#6 帧选择质量评测:题集 16 条期望 + 判定逻辑 10 测;2026-11-19 深夜）
→ **598**（B站扫码登录半自动获取 SESSDATA:qr_login 3 路+login_cb 重试链 4+API 5+worker cb 1 共 12 测;2026-11-20 凌晨）
→ **629**（问答 agent harness L1:LLM client tools 透传 6+agent loop 单测 20+API 级灰度 5;2026-11-20）
→ **631**（agent 默认开:迁移 0017+默认开/无设置行专项 2 测;2026-11-20）
→ **641**（会话侧栏布局+保留策略:排序+touch / 52→50 级联删+两条流接线+50 边界 / owner 隔离 3 测,存量 2 断言改 retention-aware;2026-11-20。注:含 agent 批未提交 7 测,若其 WIP 撤回则为 634）
→ **641**（agent 流式批同日叠加 +7:client tools 流式 3+run_agent_iter 流式 4;api.md v34;与 v33 批并发共工作区,叠加态全量 641 全绿;2026-11-20）
→ **651**（质检修正批+追加批:数据修正批不动基线;追加批 serializer 往返恒等 9 测[三坑:粗体 trapped close/字面下划线/嵌套缩进]+1 xfail[标点开头粗体紧邻正文=已知限制];2026-11-22）
→ **668**（转写治本批:transcript_fix 15 测[turbo/None 参数断言+校正应用/降级/skipped/3万封顶/留痕]+worker merge 1 测;1 xfail 照旧;另有 1 项 QA 失败与本批无关 stash 实锤;2026-11-22）
→ **668**（负例集创建批:eval 侧 0 新测,全量复核实测 668 passed+1 xfailed[QA 断言精确化后];2026-11-23）
→ **680**（联网两级链批:websearch 两级链 10 测[成功不降级/432 降级映射+留痕/两级皆败抛/归一化三态/非 deepseek 不可用×3/未配 key/空结果即成功/key 不进日志]+agent 降级留痕 2 测[步骤 result+流式 status];2026-11-23）
→ **683**（审查报告 A 级修复批:store_media 启用 MAX_MEDIA_BYTES 单张 20MB 上限+MediaTooLargeError 降级链[md 退 alt/HTML 退 alt+分类计数]+快照式 3 测[拒收不落盘/边界不误伤/md 与 html 各一条降级];client.py docstring 与 DEFAULT_MAX_RETRIES=5 对齐;2026-11-23）
→ **691**（B3+B5:上传魔数判头 4 测[改名 exe 415/纯文本 docx 415/真文件不受影响/附件 415 整目录清理]+CORS preflight 4 测[放行回显/PATCH 400/非白名单 Origin 400/未列头 400];2026-11-24）
→ **696**（C1:chat/chat_stream 等价性测试 5 例[同输入双端点断言最终答案/引用/used_web/检索调用序列一致+SSE 事件序契约],先写先绿再抽 _decision_tree_answer 共享生成器;2026-11-24）
→ **699**（会话重命名 PATCH /sessions/{id}:改名生效/重命名不浮顶[updated_at 只认落消息]/404+422 校验 3 测;2026-11-25）
→ **708**（纸篓软删除 v37:DELETE 变移篓 status='archived'+trash 列表/restore/purge 三端点+30 天 arq cron 清理+重导三分类判据,+9 测;2026-11-25）
→ **710**（v38 profile 收缩到 user+has_charter 两项,测试重写 8 个净 +2[其中 3 个守住「字段不许回退」];2026-11-26）
→ **702**（个人中心整页下线 v39:GET /api/profile 随唯一消费方一起删,8 测全删;2026-11-26）
→ **713**（画像 v41:五项事实存取/缺省不动/剥空白 3 测 + 统计三分互斥与形状与 owner 隔离 3 测 + 主题解析过滤自创标签与幻觉 id/围栏 JSON 容错/坏 JSON 不抛 3 测;2026-11-26）
→ **714**（画像 v42 收一屏:自答清单 total 真实性敏感性测 1——把 total 退回 len(items) 即 FAIL;2026-11-26）
→ **715**（C4:video_keep 白名单退役改 `video_` 前缀约定,前缀自动保留+例外键集合,专项测钉死;2026-11-26）
→ **720**（抖音封面批:封面优先级 origin>cover>dynamic/跳过非http/下载存 media 内容寻址 key/下载失败返 None 不炸导入/cover_cb 必须先于视频下载 5 测;2026-11-26）

**任何新任务都不许把这个数降下来。**（本节为 2026-11-26 及更早的轨迹存档；2026-11-27 起的里程碑与当前基线见上方「测试基线」代码块。）

### 累计的已知限制（跨交付汇总，别重复踩）

1. ~~切块参数 300/250/400/480 是推导值~~ → 2026-10-31 已消融校准（维持 300，见 eval/analysis/ablation.md §12）；**代码块超 480 tok 静默截断也已修复**（按行切分）
2. **G1 的 quality 恒为 core，无区分度** —— 质量分级须由 G2 决定
3. **embeddings.vec 是 HALFVEC(1024)** —— 换不同维度的模型必须**新建表**，不能改配置
4. `.doc` / `.xlsx` / `.xls` **不支持**（显式拒绝+转换提示；`.csv` 已支持）；纯图片与**扫描件 PDF** v13/v15 起走视觉转写（需配置支持视觉的模型，**推理型网关模型不行**）
4a. ~~评测集语料漂移~~ **已闭环**（2026-11-27 挂账④复核销账）：q10 标签有效（11-18 复核单取证：回填归因不成立、生产档 rank 4 命中）；唯一真漂移 q01 的期望修订主人 2026-11-23 已批准并落地（`6a95806`，题面不动）；数字引用以 `eval/ci_*.md`(带 CI)为准
4b. **docx/pptx 内嵌图片只有占位节点、没有像素**（G0 从未提取字节）——阅读页显示为 `[图片] alt` 文字；
   **md 导入的图片才有真实字节**（v16 内容寻址存 `storage/media/`）。要补齐 docx/pptx 需另做「提取内嵌媒体」增量
5. **所有单测都用合成 fixture**，真实样本只在 `scripts/*_smoke.py` 里验 —— 真实数据曾抓出「27 测试全绿但 in_range 只剩 11.6%」
6. **问答优先用库内内容**（防瞎编，刻意选择）；库内答不了时走 `[NO_KB]` 兜底——联网搜索（Tavily）或 AI 自身知识二次回答，带标注；追问检索脱靶由问题改写缓解（线 Q 批6）
7. **API Key 不继承 .env**（多用户决策）：每个账号必须自己配，没配时上传会 400
8. **标题整理需要非推理模型** —— 推理模型（sensenva 等）会把 max_tokens 全用于 reasoning，
   `content` 返回空；实测 deepseek-flash 正常。这是模型特性，不是代码问题
9. **标题整理只作用于新导入** —— 存量已由线 R 回填脚本一次性收口（15 篇：11 rewritten + 4 该跳），幂等；新导入仍自动整理
10. **视频时长上限是双轨**：正常 yt-dlp 路径 180 分钟（2026-12-07 起，90→180；`.env` 的 `ASR_MAX_DURATION_S`（秒）可再放大，`video_extractor.py` `get_settings().asr_max_duration_s or 10800`），B 站风控走 Playwright 浏览器兜底时仍是 60 分钟（`video_extractor.py` 兜底段 `media.duration_s > 3600`）——Playwright 路径慢且脆，保守维持 60。历史：11-15 阈值 60→90 时文案没跟（12-02 修），12-07 主人 141 分钟教程被拦 → 正常轨 90→180（GPU 转写 ~30× 实时，180 分钟全程 ~40 分钟在 worker 2h 内）

### 累计的未决问题

| 状态 | 事项 |
|---|---|
| ✅ 已定 | GPU torch（cu126） |
| ✅ 已定 | `.env` 放根目录 + `config.py` 用绝对路径读 |
| ✅ 已定 | `pending_ocr` 归 `sources.parse_status`，不进 `review_runs.action` |
| ✅ 已完成 | **G2 真跑评测**（2026-10-31，deepseek-flash 全量 35 样本，ok 口径误拒率 **0/15**）；**71 条金标准 ok 口径正式报告**（2026-11-19）：test 留出集 **0/17 = 0%**（主结果）、全量 71 条 1/48 = 2.1%（那 1 条经复核为标签错误：内容是自述测试文件，章程明确不收）——报告在 `eval/runs/report_ok_71.md`+`report_ok_test.md`，论文解读在 `eval/analysis/report_ok_71_解读.md`；`metrics.py` 新增 `--ok-only` 参数（剔除 G0 解析失败，7.8%→2.1% 的差异全由 G0 挡的 3 条 `.doc`/图片造成） |
| ✅ 已闭环 | 槽 7 分层细化到 (槽位, 判定)：test 18/18 覆盖（2026-11-02 复核） |
| ✅ 已闭环 | **organizer 多章指引未触发**（2026-11-14）——根因：任务描述「按一个主题一节组织」与多章规则直接冲突，模型听前者。修复：prompt 新增【单章还是多章】块（硬性规则 + 正/误大纲示例 + 并列/递进判断标准），冲突句改为指向该块；真 LLM 双探针验证——五种并列技术→6 章 ✅、TCP 拥塞控制单主题→保持单章 ✅（无误触发） |
| ⚠️ 环境受限 | **B站 412 页面级风控**（2026-11-14）——IP 信誉被当天反复自动化访问烧坏后升级到验证码，冷却无效。已建 Playwright+SESSDATA 浏览器兜底（bilibili_extractor.py，页面能加载时是确定性方案），但 IP 信誉差时兜底也过不去；换网络（手机热点）或等数小时~一天自动恢复（2026-11-15 晨实测已恢复）。抖音不受影响 |
| ✅ 已闭环 | **导入自动建「新导入」会话撤回**（2026-11-15，主人判定设计漏洞污染问答侧栏）——ADR 0005 阶段3 撤回：worker 两处 summarize_import 调用移除、15 个存量自动会话清理、导航「后端正常」健康指示移除 + 个人中心右移 |

### 环境要点

- **Docker 必须跑**：`docker compose ps`（db + redis）
- **模型路径**：本地 `Qwen3-Embedding-0.6B`（约 1.19 GB，**不在仓库内**），路径由 `.env` 的 `EMBEDDING_MODEL_PATH` 指定（2026-11-29 从 bge-large-zh-v1.5 换装，三模型实测见交付块；embeddings.model 列随路径派生，旧 bge 1452 行向量与权重已删（ADR 0012），检索按 model 过滤）
- **配置**：`.env`（从 `.env.example` 复制；**已 gitignore，永不提交**）
- **临时服务器清理**：见 `HANDOFF.md` §3.1（必须 `taskkill /T`，曾留下 17 小时的孤儿 uvicorn）
- **LLM 上游额度（实测教训，重要）**：
  `LLM_BASE_URL` 走本机内网网关 → 上游账号池。
  ⚠️ 上游账号全部 `insufficient_quota` 时，网关把 `all_upstreams_failed` 汇总成
  **HTTP 502（不是 429）** → **重试无用**，只能等额度恢复或加账号，**别误判成代码 bug**。
  ⚠️ 网关定期探测 degraded 账号，**本身也在消耗额度**。
  ⚠️ `glm-5.2` 是**推理模型**：`max_tokens=8` 时 `content` 为空、`finish_reason=length`，
  思考进 `reasoning_content`；`probe()` 用的正是 `max_tokens=8`，**可能把推理模型误判成
  chat 不可用**（待额度恢复后验证）。正常调用 `max_tokens=800` 实测 **3.4 秒/次**，JSON 正常。
- **2026-10-30 更新**：`LLM_MODEL=glm-5.2`（主人切换，现走设置页可热改）；**arq worker 必须单独启动**
  （`uv run arq app.worker.WorkerSettings`，`start.bat` 已带）——没起 worker 导入永远「排队中」；
  问答/改写走 SSE 流式（`POST /api/qa/chat/stream`），契约见 `docs/api.md` §5。

---

## 📂 交付记录在哪（2026-11-07 拆分）

速览只讲「现在是什么样」；历史交付块按阶段归档，不再堆在这一个文件里。

| 归档文件 | 覆盖 |
|---|---|
| `delivery/2026-10-foundation.md` | 线 B 数据模型 + G0 补遗 · E / E-2 切块与向量化 · F 配置加载 |
| `delivery/2026-10-gates-retrieval.md` | G G1 · H-批1 LLM adapter · H-批2 G2 · J 政策修正 · I-批1 导入状态机 · I-批2 worker/API · K 混合检索 · M 查询 API |
| `delivery/2026-10-qa-and-eval.md` | Q-批1~10 问答/流式/设置/导出 · R 存量回填 · G2 真跑 · 切块档位重跑 |
| `delivery/2026-11.md` | 2026-11 起：视觉/扫描件/编辑/CSV/SVG/附件/评测归档/v18 渲染 |

> 2026-11-01 起的交付（视觉/扫描件/编辑/CSV/SVG/附件/评测归档/v18 渲染）已补齐交付块，见 `delivery/2026-11.md`。
> **从下一次交付起，仍按 `HANDOFF.md` §4 的格式写块**，写进对应月份的归档文件，不再往速览下面追加。

---


