$ErrorActionPreference = "Stop"
Write-Host "FINRAG prerequisites: Python 3.13, uv, Node.js 24 and pnpm."
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "uv is not installed or not on PATH." }
if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) { throw "pnpm is not installed or not on PATH." }
if (-not (Test-Path ".env")) { Copy-Item -Path ".env.example" -Destination ".env" }
uv sync --all-packages
pnpm install
Write-Host "Dependencies installed. Configure .env before live model inference."