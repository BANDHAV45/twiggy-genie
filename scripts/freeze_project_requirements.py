"""Generate direct dependency pins from the project's working virtual environment."""
import ast
from importlib.metadata import PackageNotFoundError, packages_distributions, version
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = (
    "fastapi", "uvicorn", "sqlalchemy", "pydantic", "pydantic-settings",
    "PyJWT", "mcp", "httpx", "google-genai", "jsonschema",
)
OPTIONAL = ("email-validator", "python-multipart", "python-dotenv", "tzdata", "starlette",
            "argon2-cffi", "bcrypt", "passlib", "cryptography")
DEVELOPMENT = ("pytest", "pytest-asyncio", "ruff")


def pin(name: str) -> str:
    return f"{name}=={version(name)}"


def imported_distributions() -> set[str]:
    """Include other directly imported installed libraries, not OS-specific transitives."""
    mapping = packages_distributions()
    found: set[str] = set()
    for source in (ROOT / "backend/app").rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top not in sys.stdlib_module_names and top != "backend":
                    candidates = mapping.get(top, [])
                    if len(candidates) == 1:
                        found.add(candidates[0])
    return found


def main() -> None:
    runtime = ROOT / "requirements.txt"
    development = ROOT / "requirements-dev.txt"
    if not runtime.exists():
        names = {name.lower(): name for name in (*RUNTIME, *imported_distributions())}
        pins = [pin(name) for name in names.values()]
        for name in OPTIONAL:
            try:
                if name.lower() not in names:
                    pins.append(pin(name))
            except PackageNotFoundError:
                pass
        runtime.write_text("\n".join(sorted(pins, key=str.lower)) + "\n", encoding="utf-8")
        print("Created requirements.txt from installed versions.")
    else:
        print("Existing requirements.txt preserved.")
    if not development.exists():
        lines = ["-r requirements.txt", *sorted(pin(name) for name in DEVELOPMENT)]
        development.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("Created requirements-dev.txt.")
    else:
        print("Existing requirements-dev.txt preserved.")


if __name__ == "__main__":
    main()
