#Requires -Version 5.1
<#
.SYNOPSIS
    One-command MCP server bootstrap for the Knowledge Base (Windows).

.DESCRIPTION
    Detects Python (>= 3.10), creates a venv (or uses uv), installs pinned
    dependencies, prints ready-to-paste MCP config JSON, and runs the
    self-test.  Idempotent: safe to re-run after updates.

.PARAMETER VenvDir
    Custom venv directory (default: .kb-mcp-venv in the repo root).

.EXAMPLE
    .\scripts\setup_mcp.ps1
    .\scripts\setup_mcp.ps1 -VenvDir "$env:USERPROFILE\kb-mcp-venv"
#>
param(
    [string]$VenvDir = "",
    [switch]$WithEmbeddings
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
$RepoRoot = Split-Path -Parent $ScriptDir
$ReqFile = Join-Path $ScriptDir "requirements-mcp.txt"
$EmbReqFile = Join-Path $ScriptDir "requirements-embeddings.txt"
$McpServer = Join-Path $ScriptDir "mcp_server.py"
$MinPythonMinor = 10

if (-not $VenvDir) { $VenvDir = Join-Path $RepoRoot ".kb-mcp-venv" }

function Write-Info($msg) { Write-Host "* $msg" }
function Write-Ok($msg)   { Write-Host "  + $msg" -ForegroundColor Green }
function Write-Err($msg)  { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

# ── Python check ──────────────────────────────────────────────────────────────

Write-Info "Checking Python ..."
$Python = $null
foreach ($candidate in @("python3", "python", "py")) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($cmd) {
        $ver = & $candidate -c "import sys; print(sys.version_info.minor)" 2>$null
        $major = & $candidate -c "import sys; print(sys.version_info.major)" 2>$null
        if ($major -eq "3" -and [int]$ver -ge $MinPythonMinor) {
            $Python = $cmd.Source
            break
        }
    }
}
if (-not $Python) {
    Write-Err "Python >= 3.$MinPythonMinor required but not found. Install from https://python.org"
}
$PyVer = & $Python --version 2>&1
Write-Ok "$PyVer ($Python)"

# ── Check for uv ─────────────────────────────────────────────────────────────

$UseUv = $false
$uvCmd = Get-Command "uv" -ErrorAction SilentlyContinue
if ($uvCmd) {
    $UseUv = $true
    $uvVer = & uv --version 2>$null
    Write-Ok "uv found ($uvVer) - will use uv for dependency management"
}

# ── Install dependencies ─────────────────────────────────────────────────────

if ($UseUv) {
    Write-Info "Installing dependencies with uv ..."
    try {
        & uv pip install --system -r $ReqFile 2>$null
    } catch {
        try {
            & uv pip install -r $ReqFile 2>$null
        } catch {
            Write-Info "uv system install failed; creating venv at $VenvDir"
            & $Python -m venv $VenvDir
            $UseUv = $false
            $Python = Join-Path $VenvDir "Scripts\python.exe"
            & (Join-Path $VenvDir "Scripts\pip.exe") install -q -r $ReqFile
        }
    }
} else {
    Write-Info "Creating venv at $VenvDir ..."

    try {
        & $Python -m venv $VenvDir
    } catch {
        Write-Host ""
        Write-Host "  venv creation failed. Try:"
        Write-Host "    1. Install Python from https://python.org (make sure to check 'Add to PATH')"
        Write-Host "    2. Or install uv: irm https://astral.sh/uv/install.ps1 | iex"
        Write-Err "Cannot create venv."
    }

    $Python = Join-Path $VenvDir "Scripts\python.exe"
    Write-Info "Installing dependencies with pip ..."
    & (Join-Path $VenvDir "Scripts\pip.exe") install -q -r $ReqFile
}
Write-Ok "Core dependencies installed"

# ── Optional: embeddings extras ──────────────────────────────────────────────

if ($WithEmbeddings) {
    Write-Info "Installing embedding dependencies (fastembed + numpy) ..."
    if ($UseUv) {
        try { & uv pip install --system -r $EmbReqFile 2>$null }
        catch { & uv pip install -r $EmbReqFile 2>$null }
    } else {
        & (Join-Path $VenvDir "Scripts\pip.exe") install -q -r $EmbReqFile
    }
    Write-Ok "Embedding dependencies installed"
    Write-Info "Downloading embedding model (one-time, needs huggingface.co) ..."
    & $Python $McpServer --download-embed-model
    if ($LASTEXITCODE -eq 0) {
        Write-Ok "Embedding model cached (cascade search enabled)"
    } else {
        Write-Host "  ! Model download failed; the server will run graph-only (entity) search."
    }
}

# ── Print MCP config ─────────────────────────────────────────────────────────

$PythonAbs = (Resolve-Path $Python).Path
$McpAbs = (Resolve-Path $McpServer).Path

Write-Host ""
Write-Host "--------------------------------------------------------------"
Write-Host "Ready-to-paste MCP configuration"
Write-Host "--------------------------------------------------------------"
Write-Host ""
Write-Host "> Cursor (~/.cursor/mcp.json or %USERPROFILE%\.cursor\mcp.json):"
Write-Host ""
$cursorJson = @"
{
  "mcpServers": {
    "knowledgebase": {
      "command": "$($PythonAbs -replace '\\', '\\')",
      "args": ["$($McpAbs -replace '\\', '\\')"]
    }
  }
}
"@
Write-Host $cursorJson
Write-Host ""
Write-Host "> Claude Code:"
Write-Host ""
Write-Host "  claude mcp add --scope user knowledgebase -- ``"
Write-Host "    $PythonAbs $McpAbs"
Write-Host ""
Write-Host "> Cursor Cloud Agents (.cursor/mcp.json in repo root):"
Write-Host ""
$cloudJson = @"
{
  "mcpServers": {
    "knowledgebase": {
      "command": "uv",
      "args": [
        "run",
        "--with-requirements",
        "scripts/requirements-mcp.txt",
        "python",
        "scripts/mcp_server.py"
      ]
    }
  }
}
"@
Write-Host $cloudJson
Write-Host ""
Write-Host "--------------------------------------------------------------"

# ── Self-test ─────────────────────────────────────────────────────────────────

Write-Host ""
Write-Info "Running self-test ..."
Write-Host ""
& $PythonAbs $McpAbs --self-test
$exitCode = $LASTEXITCODE
Write-Host ""
if ($exitCode -eq 0) {
    Write-Ok "Setup complete - MCP server is ready."
} else {
    Write-Err "Self-test failed (exit $exitCode). Check the output above."
}
