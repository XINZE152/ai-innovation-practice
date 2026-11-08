# ============================================================
# start_demo.ps1 — 现场答辩一键启动（PowerShell 5.1）
# 用法：在项目根目录的 PowerShell 窗口执行  .\start_demo.ps1
#       需已激活 conda 的 ai-career 环境（conda activate ai-career）
#       可选： .\start_demo.ps1 -Port 8010  指定起始端口
# 作用：注入演示种子数据 → 设置数据目录环境变量 → 启动 uvicorn
# 说明：默认 8000；若被占用会自动向后找空闲端口并打印实际地址。
#       环境变量只写入当前进程，关闭窗口即失效，不改动系统设置。
# ============================================================
param(
  [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
# 保证中文提示在非交互终端 / 重定向时也不乱码
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$DataDir = Join-Path $Root 'backend\.data\demo'
$Marker = Join-Path $DataDir 'DEMO_SEED_MARKER.json'
$SeedScript = 'backend/scripts/seed_demo_data.py'
$DataArg = 'backend/.data/demo'

Write-Host ''
Write-Host '=== 1/3 演示种子数据 ===' -ForegroundColor Cyan
$python = Get-Command python -ErrorAction SilentlyContinue
if ($null -eq $python) {
  Write-Host '未找到 python 命令，请先激活 conda 的 ai-career 环境后重试。' -ForegroundColor Red
  exit 1
}
if (Test-Path $Marker) {
  Write-Host '检测到已有演示数据，先做只读体检。'
  python $SeedScript --data-dir $DataArg --check
  if ($LASTEXITCODE -ne 0) {
    Write-Host '体检未通过，自动重建演示数据。' -ForegroundColor Yellow
    python $SeedScript --data-dir $DataArg --reset
  }
} else {
  python $SeedScript --data-dir $DataArg
}
if ($LASTEXITCODE -ne 0) {
  Write-Host '种子数据准备失败，已停止启动。' -ForegroundColor Red
  exit 1
}

Write-Host ''
Write-Host '=== 2/3 设置演示数据环境变量（仅当前终端） ===' -ForegroundColor Cyan
$envMap = [ordered]@{
  'USERS_FILE'        = Join-Path $DataDir 'users.json'
  'JOBS_FILE'         = Join-Path $DataDir 'jobs.json'
  'PROFILE_FILE'      = Join-Path $DataDir 'profile.json'
  'RESUMES_FILE'      = Join-Path $DataDir 'resumes.json'
  'INTERVIEWS_FILE'   = Join-Path $DataDir 'interviews.json'
  'USAGE_EVENTS_FILE' = Join-Path $DataDir 'usage_events.json'
  'AUDIO_TEMP_DIR'    = Join-Path $DataDir 'audio_tmp'
}
foreach ($k in $envMap.Keys) {
  [Environment]::SetEnvironmentVariable($k, $envMap[$k], 'Process')
}
foreach ($k in $envMap.Keys) {
  Write-Host ('  $env:{0} = "{1}"' -f $k, $envMap[$k])
}
Write-Host ''
Write-Host '演示账号：demo_teacher / Demo2026pass（教师）或 demo_stu_01（学生）。'
Write-Host '提醒：演示数据不是真人取证数据，不计入五/3。' -ForegroundColor Yellow

# 端口占用自动避让：本机 8000 可能被 VS Code 端口转发等进程占用
$chosen = $Port
for ($i = 0; $i -lt 20; $i++) {
  $busy = Get-NetTCPConnection -LocalPort $chosen -State Listen -ErrorAction SilentlyContinue
  if (-not $busy) { break }
  Write-Host ('端口 {0} 已被占用，改用 {1}' -f $chosen, ($chosen + 1)) -ForegroundColor Yellow
  $chosen = $chosen + 1
}
if ($busy) {
  Write-Host '连续 20 个端口都被占用，请手动指定： .\start_demo.ps1 -Port 8100' -ForegroundColor Red
  exit 1
}

Write-Host ''
Write-Host '=== 3/3 启动服务 ===' -ForegroundColor Cyan
Write-Host ('浏览器打开 http://127.0.0.1:{0}/ ；按 Ctrl+C 停止服务。' -f $chosen)
Write-Host ''
python -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port $chosen
