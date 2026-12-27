"""Apply two narrowly scoped integration edits without replacing Phase 1 files."""

import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def insert_once(source: str, marker: str, addition: str) -> str:
    if addition.strip() in source:
        return source
    if source.count(marker) != 1:
        raise RuntimeError(f"Expected one marker but found {source.count(marker)}: {marker!r}")
    return source.replace(marker, addition + marker, 1)


def main() -> None:
    main_path = ROOT / "backend/app/api/main.py"
    agent_path = ROOT / "backend/app/agent/orchestrator.py"
    original_main = main_path.read_text(encoding="utf-8-sig")
    original_agent = agent_path.read_text(encoding="utf-8-sig")

    main_source = insert_once(
        original_main,
        "from backend.app.api.auth import router as auth_router",
        "from backend.app.api.agent import router as agent_router\n",
    )
    main_source = insert_once(
        main_source,
        'app.mount("/", mcp_dispatch, name="mcp")',
        "app.include_router(agent_router)\n\n\n",
    )
    agent_source = insert_once(
        original_agent,
        "from backend.app.agent.tool_executor import SafeToolExecutor",
        "from backend.app.agent.trace_events import emit_tool_trace\n",
    )
    if "emit_tool_trace(turn.traces[-1])" not in agent_source:
        marker = "        turn.outcome_unknown |= unknown"
        if agent_source.count(marker) != 1:
            raise RuntimeError("Tool trace marker not found; no existing files changed.")
        agent_source = agent_source.replace(
            marker, marker + "\n        emit_tool_trace(turn.traces[-1])", 1
        )

    # Validate both proposed changes before writing either file.
    compile(main_source, str(main_path), "exec")
    compile(agent_source, str(agent_path), "exec")
    backup = ROOT.parent / f"twiggy-phase2-backup-{datetime.now():%Y%m%d-%H%M%S}"
    backup.mkdir(parents=True, exist_ok=False)
    shutil.copy2(main_path, backup / "main.py")
    shutil.copy2(agent_path, backup / "orchestrator.py")
    main_path.write_text(main_source, encoding="utf-8")
    agent_path.write_text(agent_source, encoding="utf-8")
    print("Phase 2 wiring installed successfully.")
    print("Backup:", backup)
    print("Existing wants_checkout() fix preserved.")
    print("New agent routes registered before the MCP catch-all.")


if __name__ == "__main__":
    main()
