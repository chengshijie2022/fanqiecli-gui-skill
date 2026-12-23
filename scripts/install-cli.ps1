# fanqie CLI 安装/自检脚本（Windows）
# 下载官方单文件二进制，校验 SHA256，安装到 %LOCALAPPDATA%\fanqie\bin 并写入用户 PATH。
# 已安装且版本可运行时直接跳过。
$ErrorActionPreference = "Stop"

$BaseUrl = if ($env:FANQIE_BASE_URL) { $env:FANQIE_BASE_URL } else { "https://api.fanqiecli.com/api/cli/releases" }
$InstallDir = if ($env:FANQIE_INSTALL_DIR) { $env:FANQIE_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA "fanqie\bin" }
$TargetPath = Join-Path $InstallDir "fanqie.exe"

# CLI 推荐版本优先读取根目录 manifest.json，缺省回退到 1.3.2
$CliVersion = "1.3.2"
$ManifestPath = Join-Path $PSScriptRoot "..\manifest.json"
if (Test-Path -LiteralPath $ManifestPath) {
    try {
        $Manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
        if ($Manifest.cli.recommended_version) { $CliVersion = [string]$Manifest.cli.recommended_version }
    } catch { }
}

# 1) 已存在则自检
$existing = $null
if (Test-Path -LiteralPath $TargetPath) { $existing = $TargetPath }
elseif (Get-Command fanqie -ErrorAction SilentlyContinue) { $existing = (Get-Command fanqie).Source }

if ($existing) {
    try {
        $ver = & $existing --version
        if ($LASTEXITCODE -eq 0 -and "$ver" -match '^fanqie ') {
            Write-Host "-> fanqie 已安装: $existing ($ver)"
            return
        }
    } catch { }
}

# 2) 探测架构
$RawArch = $env:PROCESSOR_ARCHITECTURE
$Arch = "amd64"
if ($RawArch -eq "ARM64") { Write-Host "-> 检测到 windows/arm64（使用兼容 amd64 二进制）" }

$BinName = "fanqie-windows-$Arch.exe"
$DownloadUrl = "$($BaseUrl.TrimEnd('/'))/$BinName"
$TmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("fanqie-install-" + [System.Guid]::NewGuid().ToString("N"))
$TmpBin = Join-Path $TmpDir $BinName
$TmpSha = Join-Path $TmpDir "$BinName.sha256"

Write-Host "-> 正在下载: $DownloadUrl"
New-Item -ItemType Directory -Force -Path $TmpDir | Out-Null
$Backup = $null
try {
    $BinaryUrl = if ($env:FANQIE_BASE_URL) { $DownloadUrl } else { "${DownloadUrl}?v=$CliVersion" }
    Invoke-WebRequest -Uri $BinaryUrl -OutFile $TmpBin -UseBasicParsing
    Invoke-WebRequest -Uri "$DownloadUrl.sha256" -OutFile $TmpSha -UseBasicParsing

    $Expected = ((Get-Content -LiteralPath $TmpSha -Raw).Trim() -split "\s+")[0]
    if ($Expected -notmatch '^[a-fA-F0-9]{64}$') { throw "SHA256 格式无效，已中止安装。" }

    if (Get-Command Get-FileHash -ErrorAction SilentlyContinue) {
        $Actual = (Get-FileHash -LiteralPath $TmpBin -Algorithm SHA256).Hash
    } else {
        $Sha = [System.Security.Cryptography.SHA256]::Create()
        try {
            $Stream = [System.IO.File]::OpenRead($TmpBin)
            try { $Actual = [System.BitConverter]::ToString($Sha.ComputeHash($Stream)).Replace("-", "") }
            finally { $Stream.Dispose() }
        } finally { $Sha.Dispose() }
    }
    if ($Expected -ne $Actual) { throw "SHA256 校验失败，已中止安装。" }
    Write-Host "-> SHA256 校验通过"

    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
    if (Test-Path -LiteralPath $TargetPath) { $Backup = Join-Path $TmpDir "previous.exe"; Copy-Item $TargetPath $Backup }
    Move-Item -Force $TmpBin $TargetPath

    $env:FANQIE_INSTALL_CHECK = "1"
    $CliVersion = & $TargetPath --version
    if ($LASTEXITCODE -ne 0 -or "$CliVersion" -notmatch '^fanqie [0-9]+[.][0-9]+[.][0-9]+$') {
        throw "版本检查失败"
    }
} catch {
    if ($Backup) { Move-Item -Force $Backup $TargetPath } else { Remove-Item -Force $TargetPath -ErrorAction SilentlyContinue }
    throw "安装失败，已回滚: $_"
} finally {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $TmpDir
    Remove-Item Env:\FANQIE_INSTALL_CHECK -ErrorAction SilentlyContinue
}

# 3) 写入用户级 PATH（去重）
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
$Parts = $UserPath -split ";" | Where-Object { $_ -ne "" }
if ($Parts -notcontains $InstallDir) {
    [Environment]::SetEnvironmentVariable("Path", ($Parts + $InstallDir) -join ";", "User")
    Write-Host "-> 已将 $InstallDir 加入用户 PATH"
}
if (($env:Path -split ";") -notcontains $InstallDir) { $env:Path = "$InstallDir;$env:Path" }

Write-Host "-> 安装完成: $TargetPath ($CliVersion)"
