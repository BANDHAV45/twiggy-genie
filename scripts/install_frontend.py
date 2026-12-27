"""Mount the built local React UI before the existing MCP catch-all."""

import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise RuntimeError("Build the frontend first: cd frontend; npm ci; npm run build")

    path = ROOT / "backend" / "app" / "api" / "main.py"
    source = path.read_text(encoding="utf-8-sig")
    if 'name="genie-ui"' in source:
        print("Frontend route already installed.")
        return

    marker = 'app.mount("/", mcp_dispatch, name="mcp")'
    if source.count(marker) != 1 or "from fastapi import FastAPI" not in source:
        raise RuntimeError("Expected FastAPI/MCP mount markers not found. No source changed.")

    # Avoid interfering with existing CORS, auth or route initialization.
    imports = []
    if "from pathlib import Path" not in source:
        imports.append("from pathlib import Path")
    if "from fastapi.staticfiles import StaticFiles" not in source:
        imports.append("from fastapi.staticfiles import StaticFiles")
    if imports:
        source = source.replace(
            "from fastapi import FastAPI",
            "\n".join(imports) + "\nfrom fastapi import FastAPI",
            1,
        )
    source = source.replace(
        marker,
        'frontend_dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"\n'
        'if (frontend_dist / "index.html").is_file():\n'
        '    app.mount("/genie", StaticFiles(directory=frontend_dist, html=True), name="genie-ui")\n\n\n'
        + marker,
        1,
    )
    compile(source, str(path), "exec")
    backup = ROOT.parent / f"twiggy-frontend-backup-{datetime.now():%Y%m%d-%H%M%S}"
    backup.mkdir(parents=True, exist_ok=False)
    shutil.copy2(path, backup / path.name)
    path.write_text(source, encoding="utf-8")
    print("Frontend route installed: http://127.0.0.1:8000/genie/")
    print("Backup:", backup)
    print("Restart Uvicorn to load the new route.")


if __name__ == "__main__":
    main()
