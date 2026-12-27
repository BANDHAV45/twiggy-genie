"""Apply a narrow, repeatable deployment wiring edit to the existing project."""
from datetime import datetime
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
IMPORT = "from backend.app.mcp.deployment_security import build_transport_security"
ARGUMENT = "transport_security=build_transport_security(),"
IGNORE = """# Private development and evaluation artifacts
agent_integration_source.txt
evals/**/results.json
*.sqlite
*.sqlite-wal
*.sqlite-shm
*.db-wal
*.db-shm
*.db-journal
*.sqlite3-wal
*.sqlite3-shm
*.sqlite3-journal
"""


def patch_main(source: str) -> str:
    if IMPORT not in source:
        marker = "from backend.app.mcp.authentication import MCPAuthenticationMiddleware"
        if source.count(marker) != 1:
            raise RuntimeError("Expected exactly one MCP middleware import. No files changed.")
        source = source.replace(marker, IMPORT + "\n" + marker, 1)
    if ARGUMENT not in source:
        marker = '        streamable_http_path="/mcp",'
        if source.count(marker) != 1 or "transport_security=" in source:
            raise RuntimeError("MCP constructor differs from expected source. No files changed.")
        source = source.replace(marker, marker + "\n        " + ARGUMENT, 1)
    return source


def patch_ignore(source: str) -> str:
    marker = "# Private development and evaluation artifacts"
    if marker not in source:
        return source.rstrip() + "\n\n" + IGNORE
    return source


def main() -> None:
    main_path = ROOT / "backend/app/api/main.py"
    ignore_path = ROOT / ".gitignore"
    main_before = main_path.read_text(encoding="utf-8-sig")
    ignore_before = ignore_path.read_text(encoding="utf-8-sig")
    main_after = patch_main(main_before)
    ignore_after = patch_ignore(ignore_before)
    compile(main_after, str(main_path), "exec")
    if (main_before, ignore_before) == (main_after, ignore_after):
        print("Deployment wiring already installed.")
        return
    backup = ROOT.parent / f"twiggy-deployment-backup-{datetime.now():%Y%m%d-%H%M%S-%f}"
    backup.mkdir()
    shutil.copy2(main_path, backup / "main.py")
    shutil.copy2(ignore_path, backup / ".gitignore")
    main_path.write_text(main_after, encoding="utf-8")
    ignore_path.write_text(ignore_after, encoding="utf-8")
    print("Deployment wiring installed. Backup:", backup)


if __name__ == "__main__":
    main()
