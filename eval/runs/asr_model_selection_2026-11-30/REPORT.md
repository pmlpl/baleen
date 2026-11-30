# 转写模型选型实测报告（2026-11-30）

**结论：采用 `Qwen/Qwen3-ASR-0.6B` 替换 faster-whisper-large-v3-turbo 作为中文转写主力。**

本报告与同目录 `results/*.json`、`scripts/*.py`、`samples/fleurs_zh_refs.json` 一起构成选型证据链，
用于日后复核「为什么换」「换之前各模型什么水平」。**删除候选模型权重不影响本报告的可复现性**：
按 `scripts/` 与下方「复现步骤」可重下模型重跑。

---

## 1. 测试条件

| 项 | 值 |
|---|---|
| 机器 | RTX 3060 Laptop **6GB**（桌面占用约 3.7GB，空闲 5130MB）/ i9-12900H / 32GB RAM |
| 测试集 | FLEURS `cmn_hans_cn` test 集前 **40 条**，共 **428.9 秒**，均长 10.7 秒 |
| 标注 | FLEURS 官方人工转写（参考文本） |
| 指标 | **字符级 CER**（去空白、去标点，中文标准口径） |
| 采样 | 逐条推理（非批量），`beam_size=5`（turbo）/ 贪心（其余） |

### ⚠️ 关键口径修正：中文数字归一

Paraformer / SenseVoice 输出口语数字形式（`二零一一年`、`十五米`），
而 FLEURS 参考文本用阿拉伯数字（`2011年`、`15米`）。
这是**格式约定差异，不是识别错误**，直接比对会把 CER 虚高 2 个百分点以上。

因此报告中「归 CER」= 两侧中文数字统一转阿拉伯数字后再计算。
转换实现见 `scripts/rescore_numerals.py`，已校验：`二零一一年→2011年`、`十五米→15米`、`三万只→30000只`。
turbo 与 Qwen 本身输出阿拉伯数字，归一对它们无影响（原 CER = 归 CER）。

---

## 2. 实测总表

按「归 CER」升序。

| 模型 | 架构 | 归CER 均值 | 归CER 中位 | 归CER P90 | 原CER | 速度(×实时) | 峰值显存 | 磁盘 | 载入 |
|---|---|---|---|---|---|---|---|---|---|
| Qwen3-ASR-1.7B | Audio-LLM | 5.00% | 0.00% | 20.00% | 6.36% | 6.9× | 7259MB | 4485MB | 4.4s |
| **Qwen3-ASR-0.6B ★** | Audio-LLM | **5.12%** | **0.00%** | 20.00% | 6.59% | 4.24× | **1794MB** | **1794MB** | 4.8s |
| Fun-ASR-Nano | Audio-LLM | 5.27% | 0.00% | 20.00% | 5.50% | 8.9× | 3216MB | 1896MB | 15.8s |
| Paraformer-Large | 非自回归(CIF) | 6.21% | 3.13% | 20.00% | 8.64% | **44.8×** | 871MB | **848MB** | 5.5s |
| **turbo（原生产）** | 自回归 seq2seq | 6.98% | 3.14% | 23.33% | 6.98% | 24.5× | ~800MB | 1546MB | 1.9s |
| SenseVoice-Small (GPU) | 非自回归(CTC) | 6.99% | 4.29% | 20.00% | 9.42% | 44.2× | 976MB | 900MB | 3.9s |
| SenseVoice-Small (CPU) | 非自回归(CTC) | 6.99% | 4.29% | 20.00% | 9.42% | 8.6× | — | 900MB | 2.9s |

★ = 最终选择。

### 逐条胜负（对 turbo，数字归一后）

| 候选 | 赢 | 输 | 平 |
|---|---|---|---|
| **Qwen3-ASR-0.6B** | **14** | **1** | 25 |
| Fun-ASR-Nano | 13 | 3 | 24 |
| Paraformer-Large | 12 | 7 | 21 |

40 条里有 24~25 条完全打平（干净朗读两个模型都近乎满分），差距集中在难样本。

---

## 3. 为什么选 Qwen3-ASR-0.6B

对照约束条件（体积 1GB 级 / 指标整体上升 / 低显存友好）：

| 约束 | 达标情况 |
|---|---|
| 体积 1GB 左右 | **1794MB**，比 turbo 的 1546MB 只多 16% ✅ |
| 指标整体上升 | CER 6.98% → **5.12%（降 27%）**；中位 3.14% → **0.00%** ✅ |
| 低显存友好 | **1794MB**，可与 Qwen3-Embedding-0.6B（1.2GB）共存 ✅ |
| 逐条对比 | 对 turbo **赢 14 / 输 1 / 平 25** ✅ |

### 相对 1.7B 版的取舍

CER 只差 0.12 个百分点（5.12% vs 5.00%），但：

- 磁盘 1794MB vs 4485MB（**省 2.7GB**）
- 显存 1794MB vs 4486MB（**省 2.7GB**）
- 速度 4.24× vs 3.04×（**快 40%**）

1.7B 版在 6GB 卡上载入后 **free = 0MB**（吃满全部空闲显存），无法与 embedding 共存；0.6B 版无此问题。

### ⚠️ 重要修正：批量推理下速度反超 turbo

初版报告只测了逐条推理（4.24×），据此得出"速度是代价"的结论。**该结论错误**。
补测批量推理（2026-11-30 追加，脚本 `scripts/bench_qwen06_batch.py`）后：

| batch | 速度 | 归CER | 中位 | 峰值显存 |
|---|---|---|---|---|
| 1（逐条） | 7.25× | 5.12% | 0.00% | 1653MB |
| 4 | 17.22× | 5.12% | 0.00% | 1924MB |
| 8 | 29.55× | 5.12% | 0.00% | 2339MB |
| 16 | 40.05%→40.05× | 5.12% | 0.00% | 3165MB |
| 24 | 33.84× | 5.12% | 0.00% | 3167MB |
| 32 | **41.06×** | 5.12% | 0.00% | 3468MB |

**结论翻转**：batch=16~32 时 Qwen3-ASR-0.6B 达 **40~41× 实时**，
**快于 turbo（24.5×）且 CER 更低（5.12% vs 6.98%）**，峰值显存 3.2~3.5GB，
可容纳于 6GB 卡（空闲 4839MB）。

90 分钟音频：Qwen3-ASR-0.6B 批量约 **2.2 分钟**，turbo 约 5.1 分钟。

⚠️ 以上是**短条（均长 10.7s）**的数字。上表 batch=16 的"批内总音频"只有 ~170s；
**显存驱动是每批音频秒数，不是条数**——见下节长块矩阵。

### 第三次修正：长块矩阵（ForcedAligner 共载 + 180s/30s 块，2026-11-30 接入批实测）

接入时用真实长块重测（脚本 `scripts/test_coload_long.py`，双模型共载、
`return_time_stamps=True`）。**180s 粒度在 6GB 卡上不可用**：

| 配置 | 峰值显存(torch) | smi 空闲 | 速度 | 结论 |
|---|---|---|---|---|
| bs4 × 180s 块 | **7103MB** | 195MB | 20.5× | ❌ WDDM 借共享内存跑完，生产必炸 |
| bs1 × 180s 块 | 4907MB | 189MB | 11.2× | ❌ 超 4.2GB 预算 |
| bs2 × 60s 块 | 4121MB | 859MB | 20.1× | ⚠️ 可用但慢 |
| **bs4 × 30s 块 ★生产配置** | **4150MB** | 769MB | **29.8×** | ✅ |
| bs2 × 30s 块（降级档） | 3707MB | 1475MB | 16.1× | ✅ OOM 自动降批 |

- **显存预算口径**：6GB 卡 − arq worker 常驻 Qwen3-Embedding-0.6B（1.2GB）− 桌面 ≈ 4.2GB 上限。
- **短条数字（40.05×/49.2×）对生产长视频不成立**：FLEURS 测试条均长 10.7s，
  180s 块的单块激活就 ~1.6GB。报告 §2 的批量表只适用于短条场景。
- **30s×bs4 = 每批 ~120s 音频**是预算内的吞吐最优点；静音密集的短块场景
  按平均块长自适应放大批量（`asr_worker.ASR_AUDIO_PER_BATCH_S`），
  拼接音频实测 7.5×→10.7×。
- **生产实测**（2026-11-30 端到端，抖音 Kubernetes 教学视频 1005s）：
  转写段 96s（≈10.5× 含子进程加载；turbo 估 ~41s）。语速密集视频约 25~30×。

### 真正的已知代价

**显存**：30s×bs4 共载峰值 4150MB（vs turbo ~800MB），与常驻 embedding（1.2GB）
错峰共存（转写走独立子进程，退出即释放，不与 embedding 同时跑推理）。

**推理栈变更**：CTranslate2 → transformers + `qwen-asr` 包（独立 venv 子进程）。
注：官方 `qwen-asr` 包钉死 `transformers==4.57.6`，与项目现有 `transformers 5.21.0` 冲突；
**5.21 加载该模型权重会静默全 MISSING 不报错**（AutoModel 类名对了但权重前缀
`thinker.` 不匹配——必须看 LOAD REPORT 才发现）。生产落地为
`backend/.venv-asr`（torch 2.14.1+cu126 + qwen-asr），由 `asr_bridge.py` 子进程调用。

**两个环境坑（接入批踩实）**：
1. `nagisa`（qwen-asr 依赖，日文对齐用）import 即加载 dynet 模型文件，
   **dynet 读不了含中文的安装路径**（项目在「学习项目/智能笔记库」下）——
   SenseVoice sentencepiece 同款坑。解法：`asr_worker._stub_nagisa()`
   用朴素逐字分词 stub 掉（时间戳仍有效，只影响日文词界；本库语料全中文）。
2. 子进程结果经**文件**（UTF-8 JSON）传递而非 stdout——Windows 控制台默认 GBK，
   中文段文本走 stdout 会炸。

---

## 4. 被淘汰候选的淘汰理由

| 模型 | 淘汰理由 |
|---|---|
| Qwen3-ASR-1.7B | 4485MB 磁盘 + 4486MB 显存，载入后 free=0MB 无法与 embedding 共存；CER 仅好 0.12 个百分点，性价比不成立 |
| Fun-ASR-Nano | 1896MB 磁盘尚可，但**峰值显存 3216MB**（含 LLM 解码器），CER 5.27% 略逊 0.6B，载入 15.8s 偏慢 |
| Paraformer-Large | 速度最优（44.8×）、体积最小（848MB），但 CER 6.21% 仅比 turbo 好 0.77 个百分点，且**纯中文专用**、无 99 语能力 |
| SenseVoice-Small | CER 6.99% **与 turbo 持平**，无改进；sentencepiece 不认非 ASCII 路径（需避开中文路径） |
| faster-whisper-large-v3-turbo（原生产） | 2024-10-01 发布，中文 CER 6.98%。**未删除**——保留 99 语能力，非中文内容仍需它 |

---

## 5. 架构分组（解释实测差异）

| 流派 | 代表 | 解码方式 | 实测表现 |
|---|---|---|---|
| **Audio-LLM / Speech-LLM** | Qwen3-ASR、Fun-ASR-Nano | LLM 逐 token 解码 | 最准（CER 5.0~5.3%），最慢（4~9×），显存最高 |
| **非自回归（NAR）** | Paraformer（CIF）、SenseVoice（CTC） | 一次并行输出全部字 | 最快（44×+），最省显存，精度中等 |
| **自回归 seq2seq** | Whisper turbo | 4 层解码器逐 token | 多语覆盖最强（99 语），速度居中（17~24×） |

精度差距的根源：Audio-LLM 能用语言知识纠正同音错字（如 `肠下额`→`长下颚`、`都有物质`→`都由物质`），
非自回归与 Whisper 无此能力。

---

## 6. 复现步骤

```powershell
# 1. 取测试集（695MB parquet，FLEURS cmn_hans_cn test）
curl -L -o fleurs_zh_test.parquet `
  https://hf-mirror.com/datasets/google/fleurs/resolve/main/parquet-data/cmn_hans_cn/test-00000-of-00001.parquet

# 2. 解出 40 条 wav + 参考文本（需 pyarrow）
python scripts/extract_fleurs.py 40

# 3. 模型权重
#    turbo  : 项目 models/faster-whisper-large-v3-turbo（保留）
#    qwen0.6b: hf-mirror.com/Qwen/Qwen3-ASR-0.6B
#    其余候选：见各官方仓库，均已删除本地副本

# 4. 跑基准（qwen 需独立 venv：pip install "qwen-asr"）
python scripts/bench.py turbo --device cuda
python scripts/bench_qwen06.py

# 5. 数字归一重算
python scripts/rescore_numerals.py
```

### 环境备注（踩过的坑）

- `qwen-asr` 钉死 `transformers==4.57.6`，与项目 `transformers 5.21.0` 不兼容 → 独立 venv
- `Qwen3ASRForConditionalGeneration` 权重前缀为 `thinker.`，用 `AutoModelForMultimodalLM` 会**全部权重 MISSING 且不报错**
- Qwen3-ASR 编码器要求 mel 帧数为 100 的倍数 → 音频补齐到整秒
- funasr 需 `kaldi-native-fbank`（torchaudio 缺失时的 fbank 后端）
- SenseVoice 的 sentencepiece **不认非 ASCII 路径**，中文路径下加载失败
- Paraformer/SenseVoice 需 `use_itn=True`，但本地缺 ITN 子模型时仍输出中文数字 → 靠报告 §1 的数字归一兜底

---

## 7. 文件索引

| 路径 | 内容 |
|---|---|
| `results/turbo_cuda.json` | turbo 批量，含 40 条 ref/hyp/cer |
| `results/turbo_cuda_seq.json` | turbo 逐条（含 nvidia-smi 显存采样 4518MB，含桌面占用） |
| `results/qwen06_cuda_seq.json` | **Qwen3-ASR-0.6B 逐条（最终选择）** |
| `results/qwen_cuda.json` / `qwen_cuda_seq.json` | Qwen3-ASR-1.7B 批量 / 逐条 |
| `results/fun_cuda.json` | Fun-ASR-Nano |
| `results/para_cuda.json` | Paraformer-Large |
| `results/sv_cuda.json` / `sv_cpu.json` | SenseVoice-Small GPU / CPU |
| `results/coload/`（8 份） | 接入批共载/长块显存矩阵（`test_coload*.py` 产物，含 180s 必炸实证） |
| `scripts/` | 全部基准脚本（bench*.py）+ CER 实现 + 数字归一 + 共载测试（test_coload*.py） |
| `samples/fleurs_zh_refs.json` | 40 条参考文本与时长（音频未入库） |

---

## 8. 接入落地（2026-11-30 完成）

本报告初版只完成选型；当天接入批已落地生产（提交 `11ef6d7`）：

- **架构**：`backend/.venv-asr` 独立 venv + `app/service/asr_bridge.py` 子进程桥 +
  `asr_worker.py` CLI（结果走 UTF-8 文件；nagisa/dynet 不认中文路径→朴素 stub）。
- **显存**：见 §2 长块矩阵——30s×bs4 定档，`ASR_AUDIO_PER_BATCH_S=120` 自适应批量。
- **时间戳**：ForcedAligner 逐字 → `build_segments` 句段回映射（标点保留）。
- **端到端**（抖音 Kubernetes 教学视频 1005s 重导）：转写 96s（≈10.5× 含加载）、
  LLM 自校正 24/24 全中零漏、16 图按时间戳对章正确、笔记 8 章/69 chunks 落库。
  同视频 turbo 版校正 15 处——**英文专名两引擎同病**（kubectl→kube control、
  NodePort→no port），Qwen 优势在中文同音字（滑错 1 处 vs turbo 4 处）；
  **LLM 自校正在新引擎下依然必需**。
- turbo 权重与 `faster-whisper` 包均已删（主人确认;连带 ctranslate2 与主 venv 里 36 个基准漏装野包）。
