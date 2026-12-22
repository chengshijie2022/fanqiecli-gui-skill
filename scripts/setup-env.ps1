# Python 源码模式依赖准备（仅在不使用自带 exe 时需要）。
# 定位 Python，安装 requirements.txt，并自动修补 flet-web 与新版 FastAPI 的兼容问题。
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$ReqFile = Join-Path $Root "requirements.txt"

# 定位 Python：优先 python，其次 py -3
$pyExe = $null
$pyArgs = @()
if (Get-Command python -ErrorAction SilentlyContinue) {
    $pyExe = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $pyExe = "py"
    $pyArgs = @("-3")
} else {
    throw "未找到 Python。请安装 Python 3.10+，或直接使用自带的 assets\fanqiecli_gui.exe（免 Python）。"
}
Write-Host "-> 使用 Python: $pyExe $($pyArgs -join ' ')"

# 已安装 flet 则跳过 pip
& $pyExe @pyArgs -c "import flet" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "-> 安装依赖: $ReqFile"
    & $pyExe @pyArgs -m pip install -r $ReqFile
    if ($LASTEXITCODE -ne 0) { throw "pip 安装依赖失败。" }
} else {
    Write-Host "-> flet 已安装"
}

# 兼容补丁：移除 flet_web 传给 FastAPI 构造函数的废弃参数 openapi_prefix
$patchScript = @'
import sys, pathlib
try:
    import flet_web
except Exception:
    print("NO_FLET_WEB"); sys.exit(0)
root = pathlib.Path(flet_web.__file__).parent
target = next(root.rglob("flet_fastapi.py"), None)
if not target:
    print("NO_FILE"); sys.exit(0)
text = target.read_text(encoding="utf-8")
needle = "openapi_prefix=openapi_prefix,"
if needle in text:
    text = "\n".join(ln for ln in text.splitlines() if needle not in ln)
    target.write_text(text, encoding="utf-8")
    print("PATCHED")
else:
    print("ALREADY_OK")
'@
$patchResult = & $pyExe @pyArgs -c $patchScript
Write-Host "-> 兼容补丁: $patchResult"

& $pyExe @pyArgs -c "import flet; import fastapi; import uvicorn; print('依赖校验通过')"
if ($LASTEXITCODE -ne 0) { throw "依赖校验失败。" }
