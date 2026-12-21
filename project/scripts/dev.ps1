[CmdletBinding()]
param(
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$BackendMain = Join-Path $BackendDir "app\main.py"
$Requirements = Join-Path $BackendDir "requirements.txt"
$FrontendPackage = Join-Path $FrontendDir "package.json"
$ViteBin = Join-Path $FrontendDir "node_modules\vite\bin\vite.js"
$VenvDir = Join-Path $Root ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$EnvFile = Join-Path $Root ".env"

function Assert-LastExitCode {
    param([string]$Step)
    if ($LASTEXITCODE -ne 0) {
        throw "$Step 失败，退出码 $LASTEXITCODE"
    }
}

function Import-LocalEnv {
    if (-not (Test-Path $EnvFile -PathType Leaf)) {
        return
    }
    foreach ($line in Get-Content $EnvFile) {
        $text = $line.Trim()
        if (-not $text -or $text.StartsWith("#") -or -not $text.Contains("=")) {
            continue
        }
        $parts = $text.Split("=", 2)
        $key = $parts[0].Trim()
        $value = $parts[1].Trim()
        if ($key -notmatch '^(CF_[A-Za-z0-9_]+|VITE_[A-Za-z0-9_]+)$') {
            continue
        }
        if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        [Environment]::SetEnvironmentVariable($key, $value, "Process")
    }
}

foreach ($required in @($BackendMain, $Requirements, $FrontendPackage)) {
    if (-not (Test-Path $required -PathType Leaf)) {
        throw "缺少实际启动文件：$required"
    }
}

foreach ($command in @("python", "node", "npm")) {
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
        throw "未找到命令：$command"
    }
}

Import-LocalEnv
$EnvironmentKind = if ([string]::IsNullOrWhiteSpace($env:CF_ENVIRONMENT)) { "DEV" } else { $env:CF_ENVIRONMENT.Trim().ToUpperInvariant() }
if ($EnvironmentKind -in @("DEV", "TEST") -and ([string]::IsNullOrEmpty($env:CF_DEMO_PASSWORD) -or $env:CF_DEMO_PASSWORD.Length -lt 12)) {
    throw "DEV/TEST 启动前必须在 .env 或进程环境中设置 CF_DEMO_PASSWORD，长度不少于 12 个字符；请勿将实际密码写入脚本或仓库。"
}
$Node = (Get-Command node).Source
$Npm = (Get-Command npm).Source

if (-not (Test-Path $VenvPython -PathType Leaf)) {
    & python -m venv $VenvDir
    Assert-LastExitCode "创建 Python 虚拟环境"
}

if (-not $SkipInstall) {
    & $VenvPython -m pip install -r $Requirements
    Assert-LastExitCode "安装后端依赖"
    Push-Location $FrontendDir
    try {
        & $Npm ci
        Assert-LastExitCode "安装前端依赖"
    }
    finally {
        Pop-Location
    }
}

if (-not (Test-Path $ViteBin -PathType Leaf)) {
    throw "缺少 Vite 入口，请先安装前端依赖：$ViteBin"
}

$BackendProcess = $null
$FrontendProcess = $null

try {
    $BackendArguments = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000")
    if ($EnvironmentKind -eq "DEV") {
        $BackendArguments += @("--reload", "--reload-dir", "app")
    }
    $BackendProcess = Start-Process -FilePath $VenvPython -ArgumentList $BackendArguments -WorkingDirectory $BackendDir -PassThru -NoNewWindow
    $FrontendProcess = Start-Process -FilePath $Node -ArgumentList @("`"$ViteBin`"") -WorkingDirectory $FrontendDir -PassThru -NoNewWindow
    Write-Host "CampusFlow 后端：http://127.0.0.1:8000/api/health"
    Write-Host "CampusFlow 前端：http://127.0.0.1:5173 或 http://[::1]:5173"
    Write-Host "停止：在当前终端按 Ctrl+C，脚本将尝试结束后端 PID $($BackendProcess.Id) 和前端 PID $($FrontendProcess.Id)。"
    while (-not $BackendProcess.HasExited -and -not $FrontendProcess.HasExited) {
        Start-Sleep -Seconds 2
    }
    if ($BackendProcess.HasExited) {
        Write-Warning "后端进程已退出，请检查上方日志。"
    }
    if ($FrontendProcess.HasExited) {
        Write-Warning "前端进程已退出，请检查上方日志。"
    }
}
finally {
    foreach ($process in @($BackendProcess, $FrontendProcess)) {
        if ($null -ne $process) {
            try {
                if (-not $process.HasExited) {
                    Stop-Process -Id $process.Id -Force -ErrorAction Stop
                }
            }
            catch {
                Write-Warning "进程 PID $($process.Id) 未能自动停止，请手动检查。"
            }
        }
    }
}
