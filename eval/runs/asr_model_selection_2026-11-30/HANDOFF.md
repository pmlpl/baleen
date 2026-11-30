# 转写模型切换 · 交接状态（2026-11-30）

## 已定的决策

**中文转写改用 `Qwen3-ASR-0.6B`，删除 `faster-whisper-large-v3-turbo`。**

依据（本人真实库数据，非推测）：
- 视频来源 47 个：**B站 15 + 抖音 32 + YouTube 0**，全部中文平台
- 转写文本中文占比 10~30%（3500~7900 中文字/篇）
- 纯英文笔记仅 3 篇，且**非视频转写来源**
- → 无英文/小语种视频需求，可放弃 turbo 的 99 语能力

## 实测数据（40 条 FLEURS 中文，429 秒）

| 模型 | 磁盘 | 显存 | 速度 | CER 均值 | CER 中位 |
|---|---|---|---|---|---|
| Qwen3-ASR-0.6B **batch=16** | 1.8G | 3166MB | **49.2×** | **5.12%** | **0.00%** |
| Qwen3-ASR-0.6B batch=32 | 1.8G | 3468MB | 41.1× | 5.12% | 0.00% |
| Qwen3-ASR-0.6B 逐条 | 1.8G | 1653MB | 7.25× | 5.12% | 0.00% |
| turbo | 1.6G | ~800MB | 24.5× | 6.98% | 3.14% |

**逐条胜负：Qwen 赢 14 / 输 1 / 平 25。**

⚠️ 核心教训：**必须批量推理**。逐条只有 7×，batch=16 才有 49×。
早期误判"速度是代价"就是只测了逐条。

## 两个配套件（关键）

### ① ForcedAligner-0.6B —— **必须**
生产代码 `video_extractor.py:98` 依赖 `transcript_segments: [{start, end, text}]`。
Qwen3-ASR 源码明确：`return_time_stamps=True requires forced_aligner`。
- 体积 1750MB，Apache-2.0
- `MAX_FORCE_ALIGN_INPUT_SECONDS = 180`（3 分钟一块）
- 下载中：**600/1751MB**

### ② VAD —— 可选，非硬依赖

## 当前 models/ 目录

```
models/
├── Qwen3-ASR-0.6B              1.8G  ✅ 完成
├── Qwen3-ForcedAligner-0.6B    786M  ⏳ 下载中 (600/1751MB 权重)
├── Qwen3-Embedding-0.6B        1.2G  ✅ 原有保留
└── faster-whisper-large-v3-turbo 1.6G ⚠️ 待删除（代码接入成功后再删）
```

C 盘剩余 26GB。

## 下一步执行顺序（不要跳步）

1. **等 ForcedAligner 下完**（`/d/asr_bench/dl_align.py` 后台跑，日志 `/d/asr_bench/dl_align.log`）
2. **实测 ASR + Aligner 同时加载**在 6GB 卡是否 OOM
   - 预估：ASR 1500 + Aligner ~1500 + 批量开销 500~900 = 3.5~4.0GB
   - 空闲 4839MB，理论够，但需实测确认
3. **接入 `video_extractor.py`**，产出 `{start, end, text}` 结构
4. **真实视频跑一遍验证**（markdown 拼接、章节、字幕都对）
5. **确认通过后删 turbo**

## 技术障碍（已查清）

**transformers 版本冲突**：
- 项目 venv：`transformers 5.21.0`
- `qwen-asr` 钉死：`transformers 4.57.6`
- 5.21 虽有 `Qwen3ASRForConditionalGeneration` 类，但**权重前缀 `thinker.` 不匹配，加载会静默全 MISSING**（已实测踩坑）

**唯一干净解法**：独立 venv（`D:\asr_bench\qv` 已验证可用），通过子进程/HTTP 调用。
模型文件留在 `models/` 不动。

**Docker 已否决**：实测容器内显存 = 宿主机 6144MiB，物理隔离不扩容。

**中文路径**：Qwen3-ASR 从 `models/`（含中文路径）加载**实测正常**（2.2s）。
SenseVoice 那种 sentencepiece 才不认非 ASCII。

## 证据归档

`baleen/eval/runs/asr_model_selection_2026-11-30/`
- `REPORT.md`（含批量修正章节）
- `results/*.json`（9 份 × 40 条逐条 ref/hyp/cer）
- `scripts/*.py`（11 个基准脚本）
- `samples/fleurs_zh_refs.json`（40 条参考文本）

## 已删除（保留证据，权重不保留）

Fun-ASR-Nano、Paraformer-Large、SenseVoice-Small、Qwen3-ASR-1.7B
