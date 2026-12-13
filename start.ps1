# Chạy ứng dụng quản lý Eink Fleet tại http://127.0.0.1:8765
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) {
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
}
Start-Process "http://127.0.0.1:8765"
.\.venv\Scripts\python.exe -u -m eink.server