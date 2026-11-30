@echo off
REM ===== baleen one-click STOP =====
REM 双击即停全套(worker/API/web + db/redis)。实现在 stop.ps1。
REM 为什么不能只靠 X 掉窗口:见 stop.ps1 头注释(spawn 子进程收不到窗口关闭事件,会变孤儿)。
REM 只想预览会杀谁: powershell -ExecutionPolicy Bypass -File stop.ps1 -Dry
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
pause
