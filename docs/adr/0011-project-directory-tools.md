# ADR 0011：项目目录问答（给 agent 三个文件工具，而不是把项目压成摘要）

- **日期**：2026-11-30
- **状态**：已采纳并已实现（迁移 0024）
- **关联**：`docs/adr/0010-qa-agent-harness.md`（L1 受控自主）、`docs/api.md` §6b（v48）、
  `app/service/qa/project_tools.py`、`tests/api/test_projects.py`

## 背景

主人要把 baleen 当**学习项目**的工具：一边问，一边让 AI 把项目里的代码和文档讲明白。
当时卡住——📎 附件只能上传单个文件，单个文件还在 40000 字符处被
`app/service/qa/file_analyzer.py` 的 map-reduce 压成一份要点报告。

这跟「学习」的矛盾是结构性的：**学项目需要的是「我能自己翻」，不是「先给我一份摘要」**。
摘要一压，目录结构没了、文件边界没了、代码和文档的对应关系没了，AI 只能在摘要上打转，
讲不出真实实现。

Claude Code / ZCode / DeepSeek Harness 的做法（上网核实过）是同一个：
**不压缩，给工具** —— `Glob` 找文件、`Read` 读单文件（25,000 token 分页）、
`Grep`（ripgrep）跨文件搜；子代理在自己的上下文里钻项目、只回摘要。

关键前提：baleen 后端就跑在用户本机（`uv run`），和 Harness 同理 ——
**不需要上传压缩包、不需要入库、不需要复制文件，存一条路径记录即可。**

## 决策

### 1. 形态：导入与选用都在问答页「📁」弹层（设置页只做管理）

主人拍板 + 同日三轮验收反馈迭代出来的最终形态（不是「每次填路径」）：

- **问答页「📁」弹层 = web 版目录浏览器**：点盘符逐层进目录 →「选定此文件夹」，
  或地址栏粘贴路径回车直达；**名称自动取末段文件夹名，不填表单**——浏览器安全模型
  拿不到文件夹选择对话框的绝对路径（`webkitdirectory` 只给相对路径），而项目问答必须
  拿真实路径让后端直接读磁盘，所以由后端（就在本机）列目录（`GET /api/projects/browse`，
  只列子目录名）；已导入过的项目在弹层底部点选即用；
- **设置页只做管理**（列表 + 删除）——「添加项目」入口从设置页移除（同功能一个入口）；
- **新会话（还没发过消息）也能选**：`ChatRequest.project_id` 只在建新会话时生效，
  首问就带项目上下文；已有会话传了忽略（切换走 `PATCH`，一个动作一个入口）；
- 不选 = 纯问答（现状，行为字节一致）；
- 选用是**会话属性**（`qa_sessions.active_project_id`），所以打开旧会话仍是同一个项目
  （`GET /sessions/{id}` 回 `active_project_id/name` 回显 chip），不用每轮重发。

> **演进记录**：初版形态是「设置页登记（名称+路径表单）+ 问答页选用」。主人验收
> 三连反馈驱动两次修订：v49（新会话点不了「📁」+ 弹层样式副本用了不存在的
> `--paper` 变量=毛玻璃空壳）→ 导入移进弹层、弹层改用全局 `.slash-menu card` 零副本；
> v50（「难道不是打开资源管理器选文件夹吗？名称肯定就是文件夹名称了」）→ 名称输入框
> 删掉、弹层改成目录浏览器。

### 2. 沙箱边界在代码层，不靠模型自觉

所有路径都经 `resolve_within`：绝对路径、`..` 逃出、符号链接指向 root 之外一律拒绝。
排除目录（`.git`/`node_modules`/`venv`/`__pycache__` 等 19 项）与二进制扩展名不进树、不被扫。
大文件分页（>256KB 必须带 offset/limit）、命中数封顶（80 条）。

**实现教训**（2026-11-30 测试抓到）：绝对路径判定必须在**剥斜杠之前**。
原先 `.strip("/")` 会把 `/etc/passwd` 剥成 `etc/passwd`，变成项目内的相对路径放行 ——
一个真实的沙箱逃逸。

### 3. 三个工具，预算两道闸

`list_dir` / `read_file` / `grep_code`，挂在现有 L1 agent loop 旁边
（`app/service/qa/agent.py`，与 `search_kb`/`search_web` 同构）。
工具结果先按 `TOOL_RESULT_TOKEN_BUDGET`（6000）截断，**再**进窗口 —— 两道闸都不放水。

`grep_code` 用纯 Python + `fnmatch`，**不引 ripgrep**：项目是本机目录不是海量语料，
`Path.rglob` 够用；模型传正则进来只会得到「按字面找」，所以明确是子串匹配。

### 4. 项目文件树进 system，**绝不进 `llm_content`**

这是本 ADR 最重要的一条约束，也是最容易被未来重构弄坏的一条。

`llm_user_text` 取自 `build_qa_messages` 的 user 消息（`app/service/qa/chat.py`），
落库进 `qa_messages.llm_content`，**下一轮原样重放**（既有语义，附件也这么走）。
所以一棵 15k token 的目录树若进 user 消息，会在 20 轮会话里被重放 20 次，直接烧穿上下文。

因此项目树只作为 **agent 的一条独立 system 消息**注入（`AGENT_ADDENDUM` 之后），
字节跨轮不变 → 前缀缓存命中，且不污染 `llm_content`。
`tests/api/test_projects.py::test_llm_content_cannot_carry_project_tree` 专门钉住这条不变量。

### 5. 工具门控默认关

`project_root is None` 时三个工具**不注册**、system 无项目段 ——
不选项目的会话行为与 v47 字节一致（前缀缓存不受影响）。
`tests/service/qa/test_agent.py` 原有的三处 `sent["tools"]` 断言逐字不变即是证明。

**实现教训**（同日测试抓到）：原「bad args」闸只认 `query` 参数，会把项目工具
（参数是 `path`/`pattern`）误判成「参数缺失」，永远走不到工具分支。
该校验现在只作用于 `search_kb`/`search_web`。

**实现教训**（同日真机 e2e 抓到）：项目探索是正业不是失控——deepseek-flash
一轮会**并发读十几个文件**，默认 `AGENT_MAX_STEPS=6`/`AGENT_TIME_BUDGET_S=120`
首问就耗尽 → 回落决策树 = 把项目上下文整个丢掉、转头去搜网（答案变成搜网猜的）。
项目模式预算上浮为 `PROJECT_MAX_STEPS=12`/`PROJECT_TIME_BUDGET_S=240`（只上浮
不调低；不选项目的会话预算与现状完全一致）。

## 代价与已知限制

- 每轮多一条 system 消息（项目树），token 成本随项目规模增长；
  条目超 300 时按深度 3 折叠，超 token 预算按行截断并提示「用 `list_dir` 逐层看」。
- 路径合法性只在 API 层校验（`os.path.isdir`）。目录被挪走/删掉时，
  下一次问答自动退回纯问答（`resolve_active_project` 返回 `None`），不报错。
- 多用户场景每个账号配自己的项目；baleen 不公网部署，路径不外泄。

## 挂账（二期，本 ADR 不做）

1. **图片走视觉通道**：`attach_images` 只附「最后一条 user 消息」，而工具轮之后
   消息末尾是 tool 消息，接线要小心；需要单独一批。
2. **explore 子代理**：Claude Code 最强的那招（独立上下文钻项目、只回摘要），
   要动 `qa.py` 编排层，且现在 `run_agent_iter` 是同步 generator，
   插子代理会破坏流式增量放行 —— 一期先把工具链跑顺，验证场景价值再说。

## 备选方案与为什么不选

- **上传 zip 压缩包**：跨网络边界才需要的中转格式。baleen 后端就在本机，
  压缩包只带来「解压慢 + 占空间 + 项目改了要重传」三重成本，零收益。
- **只存 `app_settings.project_root` 单列**：主人明确要「设置页展示历史导入项目列表 +
  问答页选用」，即持久列表 + 会话级选用，单列承载不了。
- **把项目文件解析后灌进笔记库（复用 G0 管线）**：等于把整个项目压成摘要再检索，
  正是本 ADR 要解决的那个病；而且会污染知识库、破坏「笔记是知识、项目是代码」的边界。