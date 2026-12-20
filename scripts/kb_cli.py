#!/usr/bin/env python3
"""kb-mcp — command line for the knowledge-base MCP server.

    kb-mcp                      run the MCP server over stdio (what clients launch)
    kb-mcp serve --http         run it over streamable HTTP (/mcp, /healthz)
    kb-mcp init                 fetch fresh data, self-test, print client config
    kb-mcp init --client claude register the server with Claude Code (user scope)
    kb-mcp init --client cursor add it to ~/.cursor/mcp.json
    kb-mcp init --with-embeddings  also download the embedding model (cascade search;
                                run through the embeddings extra, below)
    kb-mcp refresh              fetch the latest data from main now
    kb-mcp download-model       download the embedding model
    kb-mcp self-test            run the server's self-test
    kb-mcp info                 data dir, resource count, refresh status (JSON)

Run without installing:
    uvx --from git+https://github.com/Amitro123/knowledgeBase-Agent kb-mcp init
    uvx --from "kb-mcp[embeddings] @ git+https://github.com/Amitro123/knowledgeBase-Agent" \
        kb-mcp init --with-embeddings
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

GIT_SOURCE = "git+https://github.com/Amitro123/knowledgeBase-Agent"
SERVER_NAME = "knowledgebase"


def launch_command(launch: str, embeddings: bool = False) -> list[str]:
    """The command an MCP client runs to start the server.

    With embeddings, uvx installs the `embeddings` extra (fastembed), so the
    server runs cascade search instead of graph-only search."""
    if launch == "tool":  # after `uv tool install <GIT_SOURCE>` (add [embeddings] there)
        return ["kb-mcp"]
    source = f"kb-mcp[embeddings] @ {GIT_SOURCE}" if embeddings else GIT_SOURCE
    return ["uvx", "--from", source, "kb-mcp"]


def cmd_download_model(_args=None) -> int:
    m = _server()
    try:
        import fastembed  # noqa: F401
    except ImportError:
        print("fastembed is not installed. Run through the embeddings extra:\n"
              f'  uvx --from "kb-mcp[embeddings] @ {GIT_SOURCE}" kb-mcp download-model')
        return 1
    print(f"Downloading {m.EMBED_MODEL_NAME} to {m.EMBED_CACHE_DIR} (one time, ~220 MB) ...")
    if not m.download_embed_model():
        return 1
    m._embed_available = None  # let the server look again
    print(f"Done. search_mode: {m._search_mode()}")
    return 0


def _server():
    import mcp_server
    return mcp_server


def cmd_refresh(_args=None) -> int:
    m = _server()
    url = m.data_url()
    if not url:
        print("Refresh is off (repo checkout, KB_OFFLINE=1 or KB_DATA_URL empty).")
        return 0
    try:
        changed = m.refresh_data_once(url)
        m._stamp_file().touch()
    except Exception as exc:
        print(f"Refresh failed ({type(exc).__name__}: {exc}); keeping the data in {m.DATA_DIR}")
        return 1
    print(f"{'Updated' if changed else 'Already current'}: {len(m._load_resources())} resources "
          f"in {m.DATA_DIR}")
    return 0


def cmd_self_test(_args=None) -> int:
    return 0 if _server()._self_test() else 1


def cmd_info(_args=None) -> int:
    print(json.dumps(_server().health_payload(), indent=2))
    return 0


def merge_cursor_config(path: Path, command: list[str]) -> str:
    """Add or update our server in a Cursor mcp.json, keeping everything else."""
    config: dict = {}
    if path.exists():
        try:
            config = json.loads(path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{path} is not valid JSON ({exc}); fix it or add the server by hand.")
        if not isinstance(config, dict):
            raise SystemExit(f"{path} does not hold a JSON object; add the server by hand.")
    servers = config.setdefault("mcpServers", {})
    entry = {"command": command[0], "args": command[1:]}
    if servers.get(SERVER_NAME) == entry:
        return "unchanged"
    if path.exists():
        shutil.copyfile(path, path.with_suffix(path.suffix + ".bak"))
    servers[SERVER_NAME] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return "updated"


def cmd_init(args) -> int:
    m = _server()
    print(f"Data dir : {m.DATA_DIR}")
    if not args.offline:
        cmd_refresh()
    if args.with_embeddings and cmd_download_model() != 0:
        print("\nModel download failed; not configuring a client.")
        return 1
    print()
    if not m._self_test():
        print("\nSelf-test failed; not configuring a client.")
        return 1

    command = launch_command(args.launch, args.with_embeddings)
    claude_cmd = ["claude", "mcp", "add", "--scope", "user", SERVER_NAME, "--", *command]
    print()
    if args.client == "claude":
        if not shutil.which("claude"):
            print("`claude` is not on PATH. Run this where Claude Code is installed:")
            print("  " + " ".join(claude_cmd))
            return 1
        result = subprocess.run(claude_cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print((result.stderr or result.stdout).strip())
            print(f"If '{SERVER_NAME}' already exists: claude mcp remove --scope user {SERVER_NAME}")
            return result.returncode
        print(f"Registered '{SERVER_NAME}' with Claude Code (user scope). Restart Claude Code.")
        return 0
    if args.client == "cursor":
        path = Path.home() / ".cursor" / "mcp.json"
        state = merge_cursor_config(path, command)
        print(f"Cursor config {state}: {path}. Restart Cursor.")
        return 0

    print("Add the server to your client:\n")
    print("Claude Code:")
    print("  " + " ".join(claude_cmd) + "\n")
    print("Cursor (~/.cursor/mcp.json) or any client with a JSON config:")
    print(json.dumps({"mcpServers": {SERVER_NAME: {"command": command[0], "args": command[1:]}}},
                     indent=2))
    print("\nOr run `kb-mcp init --client claude` / `--client cursor` to do it for you.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kb-mcp", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="run the MCP server (default: stdio)")
    p_serve.add_argument("--http", action="store_true", help="streamable HTTP instead of stdio")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)

    p_init = sub.add_parser("init", help="fetch data, self-test, configure a client")
    p_init.add_argument("--client", choices=["claude", "cursor"], default=None)
    p_init.add_argument("--launch", choices=["uvx", "tool"], default="uvx",
                        help="uvx (default, nothing to install) or tool (after `uv tool install`)")
    p_init.add_argument("--offline", action="store_true", help="skip the data refresh")
    p_init.add_argument("--with-embeddings", action="store_true",
                        help="download the embedding model and register the server with "
                             "fastembed, for cascade search (run init through the "
                             "embeddings extra)")

    sub.add_parser("refresh", help="fetch the latest data now")
    sub.add_parser("download-model", help="download the embedding model (cascade search)")
    sub.add_parser("self-test", help="run the self-test")
    sub.add_parser("info", help="data dir, resource count, refresh status")

    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        http = getattr(args, "http", False)
        _server().serve(
            transport="streamable-http" if http else "stdio",
            host=getattr(args, "host", None),
            port=getattr(args, "port", None),
        )
        return 0
    return {
        "init": cmd_init,
        "refresh": cmd_refresh,
        "download-model": cmd_download_model,
        "self-test": cmd_self_test,
        "info": cmd_info,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
