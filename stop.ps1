# baleen 一键停全套(stop.bat 的实现)。
#
# 为什么需要它(2026-11-30 实锤):start.bat 每跑一次就多一套进程;
# X 掉窗口只杀掉 cmd/uv 这层壳,真正干活的 python(fastapi dev 的 uvicorn
# reload 子进程 / arq worker)是 multiprocessing spawn 出来的独立进程组,
# 收不到窗口关闭事件 → 变孤儿继续占着 8000/队列。两套叠加 = 请求随机分发
# + 两棵 worker 抢同一队列(两棵同时跑视频转写,显存 2x4150MB 会炸 6G 卡)。
#
# 杀法:按本仓库 venv 路径匹配(不碰 docker/ZCode/其他项目),从命中进程
# 整树杀(taskkill /T,连 spawn 孙进程一起)。空壳 cmd 窗口留着,随手关即可。
#
# 用法:
#   powershell -ExecutionPolicy Bypass -File stop.ps1          # 全停(含 docker 里的 db/redis)
#   powershell -ExecutionPolicy Bypass -File stop.ps1 -Dry    # 只列出会杀谁,不动手
#   powershell -ExecutionPolicy Bypass -File stop.ps1 -KeepDocker  # 停服务,db/redis 留着
param(
    [switch]$Dry,
    [switch]$KeepDocker
)

$ErrorActionPreference = 'Continue'

# 只匹配本项目专属路径——uv.exe 壳(cmdline 只有 "uv run arq ...")匹配不上,
# 但杀掉它子进程整树后它会自己退出。
$patterns = @(
    'baleen\backend\.venv\Scripts',   # API + worker(python / fastapi / arq / uvicorn)
    'baleen\backend\.venv-asr',       # ASR 转写子进程(视频导入时短暂存在)
    'baleen\frontend\node_modules'    # vite
)

$procs = Get-CimInstance Win32_Process | Where-Object {
    $cl = $_.CommandLine
    if (-not $cl) { return $false }
    foreach ($pat in $patterns) { if ($cl -like "*$pat*") { return $true } }
    return $false
}

if (-not $procs) {
    Write-Host "[stop] 没有发现 baleen 开发服务进程,无需清理。"
} else {
    Write-Host ("[stop] 命中 {0} 个进程:" -f @($procs).Count)
    foreach ($p in $procs) {
        $cl = $p.CommandLine
        if ($cl.Length -gt 100) { $cl = $cl.Substring(0, 100) }
        Write-Host ("  PID={0} {1}  {2}" -f $p.ProcessId, $p.Name, $cl)
    }
    if ($Dry) {
        Write-Host "[stop] -Dry:只列不杀,退出。"
    } else {
        foreach ($p in $procs) {
            # 有的进程同属一棵树,前面 /T 已经带走它,报"找不到"属预期
            taskkill /PID $p.ProcessId /T /F 2>$null | Out-Null
        }
        Write-Host "[stop] 已整树终止上面的进程。"
    }
}

if (-not $KeepDocker) {
    if ($Dry) {
        Write-Host "[stop] -Dry:跳过 docker compose stop(实际运行会停 db/redis,容器保留不删)。"
    } else {
        Push-Location "$PSScriptRoot\backend"
        docker compose stop
        Pop-Location
    }
} else {
    Write-Host "[stop] -KeepDocker:db/redis 保持运行。"
}

if ($Dry) { return }

# 复核:8000/5173 应无监听
Start-Sleep -Seconds 2
foreach ($port in 8000, 5173) {
    $left = netstat -ano | Select-String (':' + $port + '\s.*LISTENING')
    if ($left) {
        Write-Host ("[stop] WARNING: 端口 {0} 仍有监听(可能有漏网孤儿):" -f $port)
        $left | ForEach-Object { Write-Host ("  " + $_.Line) }
    } else {
        Write-Host ("[stop] 端口 {0} 已无监听。" -f $port)
    }
}
Write-Host "[stop] 完成。要重新启动整套服务:双击 start.bat。"
