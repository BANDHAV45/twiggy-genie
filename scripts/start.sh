#!/bin/sh
set -eu

PORT="${PORT:-8000}"
case "$PORT" in
    ''|*[!0-9]*) echo "PORT must be a number" >&2; exit 1 ;;
esac
DATABASE_URL="${DATABASE_URL:-sqlite:////app/runtime/twiggy.db}"
case "$DATABASE_URL" in
    postgres://*) DATABASE_URL="postgresql+psycopg://${DATABASE_URL#postgres://}" ;;
    postgresql://*) DATABASE_URL="postgresql+psycopg://${DATABASE_URL#postgresql://}" ;;
esac
MCP_SERVER_URL="${MCP_SERVER_URL:-http://127.0.0.1:${PORT}/mcp}"
export PORT DATABASE_URL MCP_SERVER_URL
python -m scripts.bootstrap_deployment
exec python -m uvicorn backend.app.api.main:app --host 0.0.0.0 --port "$PORT" --workers 1
