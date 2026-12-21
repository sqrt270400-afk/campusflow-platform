$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $ProjectRoot 'runtime'
$PythonDir = Join-Path $RuntimeDir 'python'
$PackagesDir = Join-Path $RuntimeDir 'packages'
$PythonExe = Join-Path $PythonDir 'python.exe'
$EmbedZip = Join-Path $RuntimeDir 'python-embed.zip'
$EmbedUrl = 'https://www.python.org/ftp/python/3.13.0/python-3.13.0-embed-amd64.zip'

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

if (-not (Test-Path (Join-Path $ProjectRoot '.env'))) {
    Copy-Item (Join-Path $ProjectRoot '.env.example') (Join-Path $ProjectRoot '.env')
    Write-Host '已生成 .env 配置文件。' -ForegroundColor Green
}

if (-not (Test-Path $PythonExe)) {
    Write-Host '正在准备便携版 Python 3.13 运行时...' -ForegroundColor Cyan
    if (-not (Test-Path $EmbedZip)) {
        Invoke-WebRequest -UseBasicParsing -Uri $EmbedUrl -OutFile $EmbedZip
    }
    Expand-Archive -Path $EmbedZip -DestinationPath $PythonDir -Force
}

$PthFile = Get-ChildItem -Path $PythonDir -Filter 'python*._pth' | Select-Object -First 1
if ($PthFile) {
    $lines = Get-Content $PthFile.FullName | Where-Object { $_ -ne '../packages' }
    Set-Content -Path $PthFile.FullName -Value ($lines + '../packages') -Encoding Ascii
}

$RuntimeCheck = "import fastapi, uvicorn, pydantic, websockets, httpx, PIL; print('RUNTIME_CHECK_OK')"
$PreviousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = 'SilentlyContinue'
& $PythonExe -c $RuntimeCheck 2>$null
$DependenciesReady = $LASTEXITCODE -eq 0
$ErrorActionPreference = $PreviousErrorActionPreference

if (-not $DependenciesReady) {
    Write-Host '正在通过固定镜像安装后端依赖到内置 packages 目录...' -ForegroundColor Cyan
    $PreviousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    & $PythonExe -m pip --version 2>$null
    $PipReady = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $PreviousErrorActionPreference
    if (-not $PipReady) {
        $GetPip = Join-Path $RuntimeDir 'get-pip.py'
        if (-not (Test-Path $GetPip)) {
            Invoke-WebRequest -UseBasicParsing -Uri 'https://bootstrap.pypa.io/get-pip.py' -OutFile $GetPip
        }
        & $PythonExe $GetPip --target=$PackagesDir --no-warn-script-location
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'pip 初始化失败，请检查网络后重试。' -ForegroundColor Red
            exit 1
        }
    }
    & $PythonExe -m pip install --target=$PackagesDir --upgrade -r (Join-Path $ProjectRoot 'backend\requirements.txt') --no-warn-script-location
    if ($LASTEXITCODE -ne 0) {
        Write-Host '依赖安装失败，请检查网络后重试。' -ForegroundColor Red
        exit 1
    }
}

if (-not (Test-Path (Join-Path $ProjectRoot 'frontend\dist\index.html'))) {
    $npm = Get-Command npm -ErrorAction SilentlyContinue
    if ($npm) {
        Write-Host '正在构建前端...' -ForegroundColor Cyan
        & npm --prefix (Join-Path $ProjectRoot 'frontend') ci
        & npm --prefix (Join-Path $ProjectRoot 'frontend') run build
    } else {
        Write-Host '前端构建产物缺失且未安装 Node.js，请从原始包恢复 frontend/dist 目录。' -ForegroundColor Red
        exit 1
    }
}

& $PythonExe -c $RuntimeCheck
if ($LASTEXITCODE -ne 0) {
    Write-Host '运行时自检失败。' -ForegroundColor Red
    exit 1
}

Write-Host ''
Write-Host '环境准备完成！以后双击 readme 文件夹下的一键启动.bat 即可使用，无需联网。' -ForegroundColor Green