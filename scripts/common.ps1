# Shared PowerShell helpers for DataLens AI scripts.
Set-StrictMode -Version Latest

function Get-ProjectRoot {
    return (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}

function Resolve-PythonVenv {
    param([Parameter(Mandatory)][string]$Root)
    $py = Join-Path $Root "backend\.venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $py)) {
        throw "Python virtual environment not found at '$py'. Run '.\scripts\setup.ps1' first."
    }
    $ver = & $py --version 2>&1
    if ($LASTEXITCODE -ne 0 -or $ver -notmatch "Python 3\.12") {
        throw "Expected Python 3.12 in '$py', got: $ver"
    }
    return $py
}

function Resolve-Node24Dir {
    param([Parameter(Mandatory)][string]$Root)
    $portableDir = Join-Path $Root ".tools\node-v24"
    $portableNode = Join-Path $portableDir "node.exe"
    if (Test-Path -LiteralPath $portableNode) {
        $ver = (& $portableNode --version).Trim()
        if ($ver -match "^v24\.") {
            return $portableDir
        }
    }

    $sysNode = Get-Command node -ErrorAction SilentlyContinue
    if ($sysNode) {
        $sysVer = (& $sysNode.Source --version).Trim()
        if ($sysVer -match "^v24\.") {
            return (Split-Path $sysNode.Source -Parent)
        }
        throw "Unsupported Node.js '$sysVer' detected at '$($sysNode.Source)'. Node.js 24 LTS is required (Vitest/JSDOM localStorage incompatibility under Node 26). Run '.\scripts\setup.ps1' or activate Node.js 24 LTS via nvm/fnm."
    }

    throw "Node.js 24 LTS not found. Run '.\scripts\setup.ps1' or install Node.js 24 LTS."
}

function Prepend-PathOnce {
    param([Parameter(Mandatory)][string]$Directory)
    $parts = $env:PATH -split ";"
    if ($parts -notcontains $Directory) {
        $env:PATH = "$Directory;$env:PATH"
    }
}
