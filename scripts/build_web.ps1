# scripts\build_web.ps1
# 职责：构建 Vue 前端到 web\dist（启动器缺失 dist 时自动调用，由 FastAPI 托管）
# 依赖：Node 22+ / npm / web\package.json；产物 = web\dist\index.html
# 说明：不动用户全局 npm registry；有 package-lock.json 时优先 npm ci，否则 npm install

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = Split-Path -Parent $PSScriptRoot
$web = Join-Path $root "web"
if (-not (Test-Path $web)) {
    Write-Host "[FAIL] 未找到前端目录：$web" -ForegroundColor Red
    exit 1
}

Set-Location $web

Write-Host "== 依赖检查 ==" -ForegroundColor Cyan
if (-not (Test-Path (Join-Path $web "node_modules"))) {
    if (Test-Path (Join-Path $web "package-lock.json")) {
        Write-Host "首次构建，用 npm ci 按锁文件安装依赖（npm ci 需要干净的 node_modules）..." -ForegroundColor Cyan
        npm ci
    } else {
        Write-Host "首次构建，无 package-lock.json，执行 npm install..." -ForegroundColor Cyan
        npm install
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] npm 依赖安装失败（exit=$LASTEXITCODE）" -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "node_modules 已存在，跳过安装" -ForegroundColor Cyan
}

Write-Host "== 构建 ==" -ForegroundColor Cyan
npm run build
if ($LASTEXITCODE -ne 0) {
    Write-Host "[FAIL] npm run build 失败（exit=$LASTEXITCODE）" -ForegroundColor Red
    exit 1
}

$index = Join-Path $web "dist\index.html"
if (-not (Test-Path $index)) {
    Write-Host "[FAIL] 构建完成但未产出 dist\index.html" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "[OK] 构建产物：$index" -ForegroundColor Green
Write-Host "启动方式：scripts\start_qihang.bat（FRONTEND_DIST 默认 web/dist，由 FastAPI 同源托管）" -ForegroundColor Yellow
exit 0
