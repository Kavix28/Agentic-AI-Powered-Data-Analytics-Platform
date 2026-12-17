$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$root = Get-ProjectRoot
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"

$venvPy = Resolve-PythonVenv -Root $root
$nodeDir = Resolve-Node24Dir -Root $root
Prepend-PathOnce -Directory $nodeDir

Write-Host "=== Running Backend Checks ===" -ForegroundColor Cyan
Push-Location -LiteralPath $backendDir
try {
    & $venvPy -m ruff check app tests
    if ($LASTEXITCODE -ne 0) { throw "Backend ruff lint failed." }
    & $venvPy -m pytest -v
    if ($LASTEXITCODE -ne 0) { throw "Backend pytest failed." }
} finally {
    Pop-Location
}

Write-Host "=== Running Frontend Checks (Node $(& node --version)) ===" -ForegroundColor Cyan
Push-Location -LiteralPath $frontendDir
try {
    & npm.cmd run lint
    if ($LASTEXITCODE -ne 0) { throw "Frontend ESLint failed." }
    & npm.cmd run typecheck
    if ($LASTEXITCODE -ne 0) { throw "Frontend TypeScript validation failed." }
    & npm.cmd run test
    if ($LASTEXITCODE -ne 0) { throw "Frontend Vitest suite failed." }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend production build failed." }
} finally {
    Pop-Location
}

Write-Host "All backend and frontend verification checks passed." -ForegroundColor Green
