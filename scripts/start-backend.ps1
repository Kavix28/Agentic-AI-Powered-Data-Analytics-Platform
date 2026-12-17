$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$root = Get-ProjectRoot
$backendDir = Join-Path $root "backend"
$venvPy = Resolve-PythonVenv -Root $root

# Load .env variables into process environment without overwriting existing vars
$envFile = Join-Path $root ".env"
if (Test-Path -LiteralPath $envFile) {
    Get-Content -LiteralPath $envFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $idx = $line.IndexOf("=")
            $name = $line.Substring(0, $idx).Trim()
            $val = $line.Substring($idx + 1).Trim()
            if ($name -and -not [Environment]::GetEnvironmentVariable($name, "Process")) {
                [Environment]::SetEnvironmentVariable($name, $val, "Process")
            }
        }
    }
}

$bindHost = if ($env:APP_HOST) { $env:APP_HOST } else { "127.0.0.1" }
$bindPort = if ($env:APP_PORT) { $env:APP_PORT } else { "8000" }

Write-Host "Starting DataLens AI backend on http://${bindHost}:${bindPort} ..." -ForegroundColor Cyan
Push-Location -LiteralPath $backendDir
try {
    & $venvPy -m uvicorn app.main:app --host $bindHost --port $bindPort --reload
} finally {
    Pop-Location
}
