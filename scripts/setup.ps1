$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$root = Get-ProjectRoot
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"
$envFile = Join-Path $root ".env"
$envExample = Join-Path $root ".env.example"

Write-Host "=== DataLens AI Setup ===" -ForegroundColor Cyan

# 1. Preserve existing .env; create only if missing
if (-not (Test-Path -LiteralPath $envFile)) {
    if (-not (Test-Path -LiteralPath $envExample)) {
        throw "Missing .env.example at '$envExample'."
    }
    Copy-Item -LiteralPath $envExample -Destination $envFile
    Write-Host "Created .env from .env.example (edit it to add your LLM API keys)."
} else {
    Write-Host "Existing .env preserved (not overwritten)."
}

# 2. Ensure Python 3.12 virtual environment and backend dependencies
$venvPy = Join-Path $backendDir ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPy)) {
    $sysPy = Get-Command python -ErrorAction SilentlyContinue
    if (-not $sysPy) {
        throw "Python 3.12 is required on PATH to create backend\.venv."
    }
    $pyVer = & $sysPy.Source --version 2>&1
    if ($pyVer -notmatch "Python 3\.12") {
        throw "Python 3.12 is required; found '$pyVer'."
    }
    Write-Host "Creating backend virtual environment..."
    & $sysPy.Source -m venv (Join-Path $backendDir ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Failed to create Python virtual environment." }
}

$venvPy = Resolve-PythonVenv -Root $root
Write-Host "Installing backend dependencies from requirements.txt..."
& $venvPy -m pip install -r (Join-Path $backendDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Backend pip install failed." }

# 3. Ensure Node.js 24 LTS (system v24 or project-scoped portable v24.24.0)
$nodeDir = $null
try {
    $nodeDir = Resolve-Node24Dir -Root $root
} catch {
    $zipUrl = "https://nodejs.org/dist/v24.24.0/node-v24.24.0-win-x64.zip"
    $expectedSha = "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc"
    $portableDest = Join-Path $root ".tools\node-v24"
    $tmpZip = Join-Path $env:TEMP "node-v24.24.0-win-x64.zip"
    $tmpExtract = Join-Path $env:TEMP ("node-v24-extract-" + [guid]::NewGuid().ToString("N"))

    Write-Host "Downloading project-scoped portable Node.js v24.24.0 LTS..." -ForegroundColor Yellow
    Invoke-WebRequest -Uri $zipUrl -OutFile $tmpZip
    $actualSha = (Get-FileHash -Path $tmpZip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualSha -ne $expectedSha) {
        Remove-Item -LiteralPath $tmpZip -Force -ErrorAction SilentlyContinue
        throw "Portable Node.js SHA-256 verification failed: $actualSha != $expectedSha"
    }
    Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force
    New-Item -ItemType Directory -Path (Split-Path $portableDest) -Force | Out-Null
    Move-Item -Path (Join-Path $tmpExtract "node-v24.24.0-win-x64") -Destination $portableDest
    Remove-Item -LiteralPath $tmpZip -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $tmpExtract -Recurse -Force -ErrorAction SilentlyContinue
    $nodeDir = $portableDest
}

Prepend-PathOnce -Directory $nodeDir
Write-Host ("Using Node.js " + (& node --version) + " at " + (Get-Command node).Source)

Push-Location -LiteralPath $frontendDir
try {
    Write-Host "Installing frontend dependencies via npm ci..."
    & npm.cmd ci
    if ($LASTEXITCODE -ne 0) { throw "Frontend npm ci failed." }
} finally {
    Pop-Location
}

Write-Host "Setup complete." -ForegroundColor Green
