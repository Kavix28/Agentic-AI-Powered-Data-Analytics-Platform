$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$root = Get-ProjectRoot
$frontendDir = Join-Path $root "frontend"
$nodeDir = Resolve-Node24Dir -Root $root
Prepend-PathOnce -Directory $nodeDir

Write-Host ("Starting DataLens AI frontend with Node " + (& node --version) + " on http://localhost:5173 ...") -ForegroundColor Cyan
Push-Location -LiteralPath $frontendDir
try {
    & npm.cmd run dev
} finally {
    Pop-Location
}
