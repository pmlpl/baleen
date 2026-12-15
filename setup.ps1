# baleen 一键配置(换电脑/新机器用)。setup.bat 双击入口,实现在这里。
#
# 做什么: 检查前置(uv/node/pnpm/docker)→ 建 .env → uv sync(主venv,Python由uv管理)
#         → 建 ASR venv(qwen-asr+torch cu126, 放纯英文路径 <盘符>:\venvs\baleen-asr,
#           写 .env 的 ASR_PYTHON; 中文目录下的 venv 会被 C++ 层读崩)
#         → pnpm install → docker compose up -d
#         → alembic upgrade head(带 PG 就绪重试;失败透出真实报错并指路)。
# 不自动做(需人工,脚本会提示): 装 Node/pnpm/Docker、放 models/(4.8GB)、.env 的 LLM key、
#         注册首个账号、设置页配 LLM key。
#
# 用法:
#   powershell -ExecutionPolicy Bypass -File setup.ps1           # 全自动配置
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -Dry     # 只列将做什么,不动手
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -SkipDocker  # 已有 PG/Redis,不起容器
param(
    [switch]$Dry,
    [switch]$SkipDocker
)

$ErrorActionPreference = 'Continue'
$root = $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$modelsRoot = Join-Path (Split-Path $root -Parent) 'models'
$models = @('Qwen3-Embedding-0.6B', 'Qwen3-ASR-0.6B', 'Qwen3-ForcedAligner-0.6B')

function Say([string]$m) { Write-Host "[setup] $m" }
function Have([string]$exe) { return [bool](Get-Command $exe -ErrorAction SilentlyContinue) }

Say "baleen 一键配置"
Say "仓库根: $root"

# ---------- 1. 前置检查 ----------
$missing = @()
if (-not (Have 'uv')) { $missing += 'uv' }
if (-not (Have 'node')) { $missing += 'node' }
if (-not (Have 'pnpm')) { $missing += 'pnpm' }
if (-not (Have 'docker')) { $missing += 'docker' }

if ($missing.Count -gt 0) {
    Say ("缺少前置: " + ($missing -join ', '))
    foreach ($m in $missing) {
        switch ($m) {
            'uv'     { Say "  uv     → winget install astral-sh.uv  (或 https://docs.astral.sh/uv/ 一键脚本)" }
            'node'   { Say "  node   → winget install OpenJS.NodeJS.LTS  (装完重开终端)" }
            'pnpm'   { Say "  pnpm   → corepack enable  (或 npm i -g pnpm)" }
            'docker' { Say "  docker → winget install Docker.DockerDesktop  (装完启动 Docker Desktop 一次)" }
        }
    }
    Say "装完重跑本脚本。Python 不用装 —— uv 会自动管理 3.13。"
} else {
    Say "前置 OK: uv / node / pnpm / docker 都在。"
}

# ---------- 2. 模型检查 ----------
$missM = @($models | Where-Object { -not (Test-Path (Join-Path $modelsRoot $_)) })
if ($missM.Count -gt 0) {
    Say ("模型缺: " + ($missM -join ', '))
    Say "  放到: $modelsRoot  (从原来电脑拷,或重新下载)"
    Say "  缺模型只影响视频转写; 文档导入不受影响。"
} else {
    Say "模型 OK: $modelsRoot 下三个都在。"
}

# ---------- 3. .env ----------
$envPath = Join-Path $root '.env'
if (-not (Test-Path $envPath)) {
    Say ".env 不存在 → 从 .env.example 复制"
    if (-not $Dry) {
        Copy-Item (Join-Path $root '.env.example') $envPath -Force
    }
    Say "  之后记得编辑 .env: LLM 网关/API Key, 以及 EMBEDDING_MODEL_PATH/ASR_*(若模型不在默认位)"
} else {
    Say ".env 已存在,跳过。"
}

# ---------- 4-8. 主体(前置齐全才跑) ----------
if ($missing.Count -gt 0) {
    Say "前置不全,跳过安装步骤(装完重跑)。"
} else {
    Push-Location $backend
    try {
        Say "uv sync (主 venv; Python 由 uv 自动管理)…"
        if (-not $Dry) { uv sync }

        # ASR venv 必须放纯英文路径: qwen-asr 依赖 nagisa(内嵌 dynet C++),
        # 规范化/打开非 ASCII 路径会挂(venv 放中文目录里 import 即失败)。
        # 统一放 <盘符>:\venvs\baleen-asr, 再用 .env 的 ASR_PYTHON 指过去。
        $asrVenv = Join-Path ((Split-Path $backend -Qualifier) + '\venvs\baleen-asr')
        $asrPy = Join-Path $asrVenv 'Scripts\python.exe'
        $asrOk = $false
        if (Test-Path $asrPy) {
            & $asrPy -c "import qwen_asr" *> $null
            $asrOk = ($LASTEXITCODE -eq 0)
        }
        if ($asrOk) {
            Say "ASR venv 已就绪 ($asrVenv),跳过。"
        } else {
            Say "建 ASR venv @ $asrVenv (qwen-asr + torch cu126, 下载约 2.5GB, 需几分钟)…"
            if (-not $Dry) {
                if (-not (Test-Path $asrPy)) {
                    uv venv $asrVenv --python 3.13
                    # --extra-index-url(不是 --index-url): 保留 PyPI 主索引, torch cu126 轮子从 pytorch 索引补
                    uv pip install --python "$asrVenv/Scripts/python.exe" --extra-index-url https://download.pytorch.org/whl/cu126 "torch==2.14.1+cu126" qwen-asr
                }
                if (-not (Test-Path $envPath)) {
                    Say "  .env 不存在 → 从 .env.example 复制"
                    Copy-Item (Join-Path $root '.env.example') $envPath -Force
                }
                $envLines = @(Get-Content $envPath)
                $envLines = @($envLines | Where-Object { $_ -notmatch '^ASR_PYTHON=' })
                $envLines += "ASR_PYTHON=$asrPy"
                [System.IO.File]::WriteAllLines($envPath, $envLines, [System.Text.UTF8Encoding]::new($false))
                Say "  .env 已写入 ASR_PYTHON=$asrPy"
            }
        }
    } finally { Pop-Location }

    Push-Location $frontend
    try {
        Say "pnpm install (前端依赖)…"
        if (-not $Dry) { pnpm install }
    } finally { Pop-Location }

    $dbUp = $true
    if (-not $SkipDocker) {
        Push-Location $root
        try {
            Say "docker compose up -d (PostgreSQL + Redis)…"
            if (-not $Dry) {
                docker compose up -d
                if ($LASTEXITCODE -ne 0) {
                    Say "  ⚠️ docker compose 失败,报错在上面。诊断:"
                    docker info *> $null
                    if ($LASTEXITCODE -eq 0) {
                        Say "    Docker Desktop 在运行 —— 多半是 db/redis 镜像没拉下来(没开代理时到不了 Docker Hub)。"
                        Say "    修法 A: 打开代理软件后重跑本脚本(还不行就在 Docker Desktop"
                        Say "            Settings - Resources - Proxies 里配代理)。"
                        Say "    修法 B: 没代理?从已配好的电脑拷镜像,免代理:"
                        Say "      那边: docker save -o baleen-images.tar pgvector/pgvector:pg17 redis:7-alpine"
                        Say "      这边: docker load -i baleen-images.tar  然后重跑本脚本"
                    } else {
                        Say "    Docker Desktop 没在运行。启动它(等鲸鱼图标),再重跑本脚本。"
                    }
                    Say "    数据库没起来 → 迁移先跳过,其余配置不受影响;库起来后手动: cd backend; uv run alembic upgrade head"
                    $dbUp = $false
                }
            }
        } finally { Pop-Location }
    } else {
        Say "-SkipDocker: 不起容器(自行准备 PG/Redis, 并确认 .env 的 DATABASE_URL/REDIS_URL)。"
    }

    Push-Location $backend
    try {
        if (-not $dbUp) {
            Say "alembic upgrade head: 跳过(数据库容器没起来,见上面的修法)。"
        } else {
            # docker compose up -d 是异步的,PG 可能要几秒才就绪;alembic 重试几次
            Say "alembic upgrade head (数据库迁移)…"
            if (-not $Dry) {
                $done = $false
                $lastOut = ''
                for ($i = 1; $i -le 5 -and -not $done; $i++) {
                    $lastOut = (uv run alembic upgrade head 2>&1 | Out-String)
                    if ($LASTEXITCODE -eq 0) { $done = $true }
                    else {
                        Say "  迁移失败(第 $i/5 次),PG 可能未就绪,3 秒后重试…"
                        Start-Sleep -Seconds 3
                    }
                }
                if (-not $done) {
                    Say "  最后一次的完整报错:"
                    Say $lastOut
                    if ($lastOut -match 'ConnectionRefused') {
                        Say "  ⚠️ 连不上数据库 —— db 容器没起来(最常见根因: 镜像没拉下来=没开代理)。"
                        Say "     先解决上面 docker compose 的报错,再手动迁移: cd backend; uv run alembic upgrade head"
                    } else {
                        Say "  ⚠️ alembic 仍未成功,手动重看: cd backend; uv run alembic upgrade head"
                    }
                }
            }
        }
    } finally { Pop-Location }
}

# ---------- 9. 收尾 ----------
Say ""
Say "配置阶段完成。接下来(需人工):"
Say "  1) 编辑 .env 配好 LLM 网关/API Key (不配无法导入)"
Say "  2) 双击 start.bat  (自动起 db+worker+API+前端)"
Say "  3) 浏览器开 http://localhost:5173 , 注册第一个账号(必须是你自己)"
Say "  4) 设置页填 LLM API Key"
if ($Dry) { Say "  (本次 -Dry: 只列未做)" }
