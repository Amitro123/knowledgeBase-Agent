#!/usr/bin/env bash
# setup_mcp.sh — One-command MCP server bootstrap for the Knowledge Base.
#
# Detects the best available Python tool chain (uv > venv), installs
# pinned dependencies, prints ready-to-paste MCP config JSON, and runs
# the self-test.  Idempotent: safe to re-run after updates.
#
# Usage:
#   bash scripts/setup_mcp.sh            # or: chmod +x && ./scripts/setup_mcp.sh
#   bash scripts/setup_mcp.sh --venv-dir ~/my-kb-venv   # custom venv path

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
REQ_FILE="$SCRIPT_DIR/requirements-mcp.txt"
MCP_SERVER="$SCRIPT_DIR/mcp_server.py"
MIN_PYTHON_MINOR=10
DEFAULT_VENV_DIR="$REPO_ROOT/.kb-mcp-venv"
EMB_REQ_FILE="$SCRIPT_DIR/requirements-embeddings.txt"

# ── Helpers ───────────────────────────────────────────────────────────────────

die()  { echo "ERROR: $*" >&2; exit 1; }
info() { echo "• $*"; }
ok()   { echo "  ✓ $*"; }

# ── Parse args ────────────────────────────────────────────────────────────────

VENV_DIR="$DEFAULT_VENV_DIR"
WITH_EMBEDDINGS=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --venv-dir) VENV_DIR="$2"; shift 2 ;;
    --with-embeddings) WITH_EMBEDDINGS=true; shift ;;
    --help|-h) echo "Usage: $0 [--venv-dir PATH] [--with-embeddings]"; exit 0 ;;
    *) die "Unknown argument: $1" ;;
  esac
done

# ── Python version check ─────────────────────────────────────────────────────

info "Checking Python …"
PYTHON=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    ver=$("$candidate" -c "import sys; print(f'{sys.version_info.minor}')" 2>/dev/null || echo "0")
    major=$("$candidate" -c "import sys; print(sys.version_info.major)" 2>/dev/null || echo "0")
    if [[ "$major" == "3" && "$ver" -ge "$MIN_PYTHON_MINOR" ]]; then
      PYTHON="$candidate"
      break
    fi
  fi
done
[[ -n "$PYTHON" ]] || die "Python >= 3.$MIN_PYTHON_MINOR required but not found."
PY_VER=$("$PYTHON" --version)
ok "$PY_VER ($(command -v "$PYTHON"))"

# ── Check for uv ─────────────────────────────────────────────────────────────

USE_UV=false
UV_CMD=""
for uv_candidate in uv "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
  if command -v "$uv_candidate" >/dev/null 2>&1; then
    UV_CMD="$uv_candidate"
    break
  fi
done
if [[ -n "$UV_CMD" ]]; then
  USE_UV=true
  UV_VER=$("$UV_CMD" --version 2>/dev/null || echo "unknown")
  ok "uv found ($UV_VER) — will use uv for dependency management"
fi

# ── Install dependencies ─────────────────────────────────────────────────────

if $USE_UV; then
  info "Installing dependencies with uv …"
  "$UV_CMD" pip install --system -r "$REQ_FILE" 2>/dev/null \
    || "$UV_CMD" pip install -r "$REQ_FILE" 2>/dev/null \
    || {
      info "uv system install failed; creating venv at $VENV_DIR via uv"
      "$UV_CMD" venv "$VENV_DIR" -p "$PYTHON" 2>/dev/null || {
        info "uv venv failed too; falling back to python -m venv"
        USE_UV=false
      }
    }
  if $USE_UV && [[ -d "$VENV_DIR" ]]; then
    PYTHON="$VENV_DIR/bin/python"
    "$VENV_DIR/bin/pip" install -q -r "$REQ_FILE" 2>/dev/null || "$UV_CMD" pip install --prefix "$VENV_DIR" -r "$REQ_FILE"
  elif $USE_UV; then
    PYTHON=$(command -v python3 || command -v python)
  fi
else
  info "Creating venv at $VENV_DIR …"

  if ! "$PYTHON" -m venv "$VENV_DIR" 2>/dev/null; then
    PY_MINOR=$("$PYTHON" -c "import sys; print(sys.version_info.minor)")
    echo ""
    echo "  venv creation failed. On Ubuntu/Debian, install the venv package:"
    echo ""
    echo "    sudo apt-get install -y python3.$PY_MINOR-venv"
    echo ""
    echo "  On Fedora/RHEL:"
    echo ""
    echo "    sudo dnf install -y python3-libs"
    echo ""
    echo "  On macOS (Homebrew):"
    echo ""
    echo "    brew install python@3.$PY_MINOR"
    echo ""
    echo "  On Arch Linux:"
    echo ""
    echo "    sudo pacman -S python"
    echo ""
    die "Cannot create venv. Install the package above and re-run this script."
  fi

  PYTHON="$VENV_DIR/bin/python"
  info "Installing dependencies with pip …"
  "$VENV_DIR/bin/pip" install -q -r "$REQ_FILE"
fi
ok "Core dependencies installed"

# ── Optional: embeddings extras ───────────────────────────────────────────────

if $WITH_EMBEDDINGS; then
  info "Installing embedding dependencies (fastembed + numpy) …"
  if $USE_UV && [[ ! -d "$VENV_DIR" ]]; then
    "$UV_CMD" pip install --system -r "$EMB_REQ_FILE" 2>/dev/null || "$UV_CMD" pip install -r "$EMB_REQ_FILE"
  elif [[ -d "$VENV_DIR" ]]; then
    "$VENV_DIR/bin/pip" install -q -r "$EMB_REQ_FILE"
  else
    pip install -q -r "$EMB_REQ_FILE"
  fi
  ok "Embedding dependencies installed"
  info "Downloading embedding model (one-time, needs huggingface.co) …"
  if "$PYTHON" "$MCP_SERVER" --download-embed-model; then
    ok "Embedding model cached (entity-hybrid mode enabled)"
  else
    echo "  ! Model download failed; the server will run in entity (keyword+graph) mode."
  fi
fi

# ── Print MCP config ─────────────────────────────────────────────────────────

PYTHON_ABS="$(cd "$(dirname "$PYTHON")" && pwd)/$(basename "$PYTHON")"
MCP_ABS="$(cd "$(dirname "$MCP_SERVER")" && pwd)/$(basename "$MCP_SERVER")"

echo ""
echo "──────────────────────────────────────────────────────────────"
echo "Ready-to-paste MCP configuration"
echo "──────────────────────────────────────────────────────────────"
echo ""
echo "▸ Cursor (~/.cursor/mcp.json):"
echo ""
cat <<EOF
{
  "mcpServers": {
    "knowledgebase": {
      "command": "$PYTHON_ABS",
      "args": ["$MCP_ABS"]
    }
  }
}
EOF
echo ""
echo "▸ Claude Code:"
echo ""
echo "  claude mcp add --scope user knowledgebase -- \\"
echo "    $PYTHON_ABS $MCP_ABS"
echo ""
echo "▸ Cursor Cloud Agents (.cursor/mcp.json in repo root):"
echo ""
cat <<EOF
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
EOF
echo ""
echo "──────────────────────────────────────────────────────────────"

# ── Self-test ─────────────────────────────────────────────────────────────────

echo ""
info "Running self-test …"
echo ""
"$PYTHON_ABS" "$MCP_ABS" --self-test
exit_code=$?
echo ""
if [[ $exit_code -eq 0 ]]; then
  ok "Setup complete — MCP server is ready."
else
  die "Self-test failed (exit $exit_code). Check the output above."
fi
