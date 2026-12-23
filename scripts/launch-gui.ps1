# 一键启动 fanqiecli GUI（无控制台黑框）。
# 流程：CLI 自检/安装 → 优先启动自带 windowed exe（免 Python、无黑框）→ 否则准备依赖后源码启动。
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$CliInstaller = Join-Path $PSScriptRoot "install-cli.ps1"
$EnvSetup = Join-Path $PSScriptRoot "setup-env.ps1"
$ExePath = Join-Path $Root "assets\fanqiecli_gui.exe"
$PyPath = Join-Path $Root "assets\fanqiecli_gui.py"

# 1) 确保 CLI 已就绪（已安装则脚本内部秒过）
& $CliInstaller

# 2) 优先自带 exe（windowed 程序，不产生控制台窗口）
if ((Test-Path -LiteralPath $ExePath) -and ((Get-Item $ExePath).Length -gt 1MB)) {
    Start-Process -FilePath $ExePath -WorkingDirectory $Root -WindowStyle Hidden
    return
}

# 3) 回退源码模式
if (-not (Test-Path -LiteralPath $PyPath)) {
    throw "未找到可执行程序：$ExePath 与 $PyPath 均不存在。"
}
& $EnvSetup
$env:FLET_WEB = "1"
Start-Process -FilePath "python" -ArgumentList "`"$PyPath`"" -WorkingDirectory $Root -WindowStyle Hidden
