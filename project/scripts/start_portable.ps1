$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot 'backend'
$RuntimeDir = Join-Path $ProjectRoot 'runtime'
$BaseUrl = 'http://127.0.0.1:8000'
$ServerOutLog = Join-Path $RuntimeDir 'server.out.log'
$ServerErrLog = Join-Path $RuntimeDir 'server.err.log'

function Wait-Exit {
    Write-Host ''
    Write-Host '按任意键关闭本窗口...' -ForegroundColor Yellow
    try {
        $null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
    } catch {
        cmd /c pause
    }
}

function Show-ServerLog {
    if (Test-Path $ServerErrLog) {
        Write-Host ''
        Write-Host '服务日志末尾内容如下：' -ForegroundColor Yellow
        Get-Content $ServerErrLog -Tail 30 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host $_ }
    }
}

function Test-Server {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/api/health" -TimeoutSec 2
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

if (-not (Test-Path (Join-Path $ProjectRoot 'frontend\dist\index.html'))) {
    Write-Host '未找到前端构建产物 frontend/dist，请先运行readme 文件夹下的一键安装.bat 修复。' -ForegroundColor Red
    Wait-Exit
    exit 1
}

$PythonExe = Join-Path $ProjectRoot 'runtime\python\python.exe'
$RuntimeReady = Test-Path $PythonExe
if ($RuntimeReady) {
    $PreviousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    & $PythonExe -c "import fastapi, uvicorn, pydantic, websockets, httpx, PIL" 2>$null
    $RuntimeReady = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $PreviousErrorActionPreference
}

if (-not $RuntimeReady) {
    Write-Host '正在准备固定版本的内置运行时和依赖，请保持网络连接...' -ForegroundColor Yellow
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'setup_portable.ps1')
    if ($LASTEXITCODE -ne 0) {
        Write-Host '依赖下载安装失败，请检查网络后重试，或手动运行 readme 文件夹下的一键安装.bat。' -ForegroundColor Red
        Wait-Exit
        exit 1
    }
}

if (-not $env:CF_ENVIRONMENT) {
    $env:CF_ENVIRONMENT = 'DEV'
}

$DatabasePath = Join-Path $BackendDir "data\campusflow_$($env:CF_ENVIRONMENT.ToLower()).db"
if (-not (Test-Path $DatabasePath)) {
    Write-Host '首次运行需要初始化演示数据。' -ForegroundColor Yellow
    $secure = Read-Host '请设置本地演示密码（不少于 12 个字符，输入不回显）' -AsSecureString
    $plain = [System.Net.NetworkCredential]::new('', $secure).Password
    if ($plain.Length -lt 12) {
        Write-Host '密码不足 12 个字符，已取消启动。' -ForegroundColor Red
        Wait-Exit
        exit 1
    }
    $env:CF_DEMO_PASSWORD = $plain
}

if (Test-Server) {
    Write-Host '检测到服务已在运行，已直接打开页面，本窗口可以关闭。' -ForegroundColor Green
    Start-Process $BaseUrl
    Wait-Exit
    exit 0
}

Write-Host '正在启动 CampusFlow 服务...' -ForegroundColor Cyan
Write-Host "使用运行时：$PythonExe"
$server = Start-Process -FilePath $PythonExe -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000') -WorkingDirectory $BackendDir -WindowStyle Hidden -RedirectStandardOutput $ServerOutLog -RedirectStandardError $ServerErrLog -PassThru

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    if (Test-Server) {
        $ready = $true
        break
    }
    if ($server.HasExited) {
        break
    }
    Start-Sleep -Milliseconds 500
}

if (-not $ready) {
    Write-Host '服务启动失败。若日志提示 8000 端口被占用，请先关闭占用程序后重试。' -ForegroundColor Red
    Show-ServerLog
    if (-not $server.HasExited) {
        Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
    }
    Wait-Exit
    exit 1
}

Write-Host ''
Write-Host '启动成功！工作台地址：http://127.0.0.1:8000' -ForegroundColor Green
Write-Host '演示账号：admin / dispatcher / algorithm / operator / acceptor / viewer'
Write-Host '密码为首次初始化时设置的本地演示密码。'
Write-Host '服务日志：project/runtime/server.err.log'
Write-Host ''
Write-Host '服务正在运行。按任意键停止服务并退出（直接关闭本窗口会保留服务）...' -ForegroundColor Yellow
Start-Process $BaseUrl
try {
    $null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
} catch {
    cmd /c pause
}
Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue