"""应用配置:全部来自环境变量(可选 .env),不硬编码任何路径与密钥。"""

import logging
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 绝对路径定位:无论从哪个 CWD 启动,都能找到仓库根的 .env(与 docker compose 共用一份)
BASE_DIR = Path(__file__).resolve().parents[2]  # backend/
ROOT_DIR = BASE_DIR.parent  # baleen/  (.env / charter.md 在这里)

log = logging.getLogger(__name__)

# 内置默认 charter(未填问卷/无 charter.md 时兜底;CHARTER 环境变量可覆盖)。
# 通用兜底,不预设用户身份——个性化的收什么/质量标准由问卷生成的 charter(DB)覆盖。
# 内容对齐 docs/note-format.md §5 内容层骨架(charter 判据 + Zettelkasten)。
DEFAULT_CHARTER = (
    "这是一个个人知识库,只收「以后还用得上」的内容。\n"
    "收:讲清一个概念或方法的笔记(有定义、有例子)、技术文档与论文整理、课程课件与复习、"
    "含「现象-原因-解决」的问题记录、手写或拍照的笔记。\n"
    "不收:无上下文的报错堆栈、纯流程流水账(只写做了什么不写为什么)、"
    "空文件与测试文件、壁纸表情包随手截图。\n"
    "判据:自己踩坑想通了为什么、给出可复现解法的是知识,收;"
    "只在复述别人定的规则、走流程、按模板汇报的不是知识,不收。\n"
    "拿不准就收下、标低质量——错误地拒掉一篇好笔记比收下一份垃圾糟得多。"
)


class Settings(BaseSettings):
    # 顺序刻意:根 .env 先读,backend/.env(若存在)覆盖它 —— 便于本地临时调试
    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://baleen:baleen@localhost:5432/baleen"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: str = "http://localhost:5173"
    # 嵌入模型本地目录(11-29 起 Qwen3-Embedding-0.6B);见 .env.example,不许硬编码绝对路径
    embedding_model_path: str = ""
    # Qwen3-ASR 转写(2026-11-30 换装批,faster-whisper turbo 退役):全部留空自动派生
    # (仓库根外 models/ + backend/.venv-asr),显式配置用于非标布局;引擎细节见
    # app/service/asr_bridge.py 与 asr_worker.py 头注释
    asr_model_dir: str = ""  # Qwen3-ASR-0.6B 目录(默认 <仓库根>/../models/Qwen3-ASR-0.6B)
    asr_aligner_dir: str = ""  # Qwen3-ForcedAligner-0.6B 目录(时间戳硬依赖)
    asr_python: str = ""  # 转写 venv 的 python(默认 backend/.venv-asr/Scripts/python.exe)
    asr_max_duration_s: int = 0  # 视频时长上限(秒);0=自动派生 180 分钟,可 .env 覆盖
    # (2026-12-07 主人 141 分钟教程:GPU 转写 ~30× 实时,180 分钟全程在 worker 2h 内;
    #  再长的视频写这里,如 14400=4 小时)
    # 首答提速:API 进程启动后后台线程预加载嵌入模型(消除第一问的冷启动等待)
    embed_warmup_on_startup: bool = True
    # 评测候选自动归档(C 路线「使用即积累」):真实导入完成后把原文件副本归档进
    # eval/candidates/(gitignore)并登记,主人复核后转正进 samples;测试 conftest 显式关
    eval_capture_enabled: bool = True

    # ---------- LLM(AGENTS.md 决策 9:OpenAI 兼容协议,用户自带 key)----------
    # v1 单库:charter 就是一个自然语言字符串,不建 knowledge_bases 表(HANDOFF §2 已拍板)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""  # 真实 key 只进 .env,永不入代码/日志
    llm_model: str = "gpt-4o-mini"
    charter: str = DEFAULT_CHARTER

    # ---------- 生图模型(OpenAI 兼容 /v1/images/generations;与 LLM 同构) ----------
    # api_key 不进这里(必须每用户在设置页自己配,不继承);base_url/model 可用 IMG_* 兜底
    img_base_url: str = ""
    img_model: str = ""

    # ---------- 认证(JWT)----------
    # ⚠️ 默认值仅供本地开发;部署前必须在 .env 里换成随机长串(改了会让已签发的 token 全部失效)
    jwt_secret: str = "dev-only-insecure-secret-change-me"
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 天

    # ---------- LLM 输出预算 ----------
    # 推理模型把 reasoning 也计入 max_tokens,给小了正文会整条为空。
    # 默认按主流长上下文模型的上限设(8192),可用 LLM_MAX_OUTPUT_TOKENS 覆盖。
    llm_max_output_tokens: int = 8192
    # 单次结构化任务的超时(秒):整理整篇比单轮问答慢得多
    llm_long_task_timeout: float = 300.0

    # ---------- B 站视频字幕导入 ----------
    # B 站 player/v2 接口带 SESSDATA cookie 才能拿到大部分视频的 CC/AI 字幕。
    # 获取方式:登录 bilibili.com → F12 → Application → Cookies → SESSDATA 的值。
    # 空=不传(部分视频的字幕可能拿不到)。
    bilibili_sessdata: str = ""

    def resolve_charter(self) -> str:
        """charter 解析优先级:``baleen/charter.md`` 全文 > `CHARTER` 环境变量 > 内置默认。

        文件存在但读取失败(权限/编码)时记 warning 并回退,绝不抛异常。
        """
        path = ROOT_DIR / "charter.md"
        if not path.exists():
            return self.charter
        try:
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("读取 %s 失败(%s),回退到内置 charter", path, exc)
            return self.charter
        return text or self.charter

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
