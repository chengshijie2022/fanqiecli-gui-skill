# 一键启动 fanqiecli GUI。
# 流程：自检/安装 CLI → 优先启动自带 exe（免 Python）→ 否则准备 Python 依赖后启动源码。
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$CliInstaller = Join-Path $PSScriptRoot "install-cli.ps1"
$EnvSetup = Join-Path $PSScriptRoot "setup-env.ps1"
$ExePath = Join-Path $Root "assets\fanqiecli_gui.exe"
$PyPath = Join-Path $Root "assets\fanqiecli_gui.py"

# 1) 确保 CLI 已就绪（已安装则脚本内部跳过）
& $CliInstaller

# 2) 优先自带 exe
if ((Test-Path -LiteralPath $ExePath) -and ((Get-Item $ExePath).Length -gt 1MB)) {
    Write-Host "-> 启动 GUI（独立 exe，免 Python）: $ExePath"
    Start-Process -FilePath $ExePath -WorkingDirectory (Get-Location).Path
    Write-Host "-> 已启动：控制台窗口显示本地地址，浏览器将自动打开界面。"
    return
}

# 3) 回退源码模式
if (-not (Test-Path -LiteralPath $PyPath)) {
    throw "未找到可执行程序：$ExePath 与 $PyPath 均不存在。"
}
Write-Host "-> 未使用 exe，准备 Python 源码模式…"
& $EnvSetup

$env:FLET_WEB = "1"
Write-Host "-> 启动 GUI（源码）: $PyPath"
Start-Process -FilePath "python" -ArgumentList "`"$PyPath`"" -WorkingDirectory (Get-Location).Path
Write-Host "-> 已启动：浏览器将自动打开界面（随机端口）。"
