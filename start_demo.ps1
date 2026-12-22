# ============================================================
# start_demo.ps1 — 现场答辩一键启动（MySQL 版，PowerShell 5.1）
# 用法：.\start_demo.ps1 [-Port 8000] [-Database ai_career_demo]
# 作用：建库建表 → 注入/体检 MySQL 演示库 → 启动 uvicorn
# ============================================================
param(
  [int]$Port = 8000,
  [string]$Database = 'ai_career_demo'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$python = Get-Command python -ErrorAction SilentlyContinue
if ($null -eq $python) {
  Write-Host '未找到 python 命令，请先激活 conda 的 ai-career 环境后重试。' -ForegroundColor Red
  exit 1
}

[Environment]::SetEnvironmentVariable('MYSQL_DATABASE', $Database, 'Process')

Write-Host ''
Write-Host "=== 1/3 初始化 MySQL 演示库 ($Database) ===" -ForegroundColor Cyan
python backend/scripts/database_setup.py
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host ''
Write-Host '=== 2/3 检查 / 注入演示种子数据 ===' -ForegroundColor Cyan
python backend/scripts/seed_demo_data.py --database $Database --check
if ($LASTEXITCODE -ne 0) {
  python backend/scripts/seed_demo_data.py --database $Database --reset
  if ($LASTEXITCODE -ne 0) { exit 1 }
}

Write-Host ''
Write-Host '演示账号：demo_teacher / Demo2026pass（教师）或 demo_stu_01（学生）。'

$chosen = $Port
for ($i = 0; $i -lt 20; $i++) {
  $busy = Get-NetTCPConnection -LocalPort $chosen -State Listen -ErrorAction SilentlyContinue
  if (-not $busy) { break }
  Write-Host ('端口 {0} 已被占用，改用 {1}' -f $chosen, ($chosen + 1)) -ForegroundColor Yellow
  $chosen = $chosen + 1
}

Write-Host ''
Write-Host '=== 3/3 启动服务 ===' -ForegroundColor Cyan
Write-Host ('浏览器打开 http://127.0.0.1:{0}/ ；按 Ctrl+C 停止服务。' -f $chosen)
python -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port $chosen
