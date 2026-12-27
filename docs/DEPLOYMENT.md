# Deployment guide

The package supplies a portable Docker build and a suggested Render + PostgreSQL route. It has not been deployed to a cloud account. Verify every step and the public health, web and authenticated MCP endpoints before submission. Hosting/database pricing, quotas, service sleep and retention depend on your chosen plans.

## 1. Prepare the repository

From the existing project root, activate its working virtual environment. Install the narrow integration edit, generate dependency manifests if missing, and run the tests:

```powershell
python -m scripts.install_phase5
python -m scripts.freeze_project_requirements
python -m pip check
python -m pytest -q
```

Verify that `requirements.txt` includes the working MCP 1.x version (the project used 1.30.0), Google GenAI, the database and authentication packages. Keep the exact working pins. Do not use MCP 2.x with this source. `requirements-dev.txt` contains test tooling. The separate PostgreSQL driver file is installed by the Docker build.

For the local SQLite database:

```powershell
python -m scripts.bootstrap_deployment
cd frontend
npm ci
npm test
npm run build
cd ..
python -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, with the same virtual environment:

```powershell
python -m scripts.smoke_remote
```

## 2. Commit safely

Check that the project does not contain secrets or private/transient artifacts. Publish the challenge dataset only if its terms permit redistribution. If distribution is restricted, arrange an authorized private repository/deployment or approved seed-file delivery before building.

```powershell
git check-ignore -v .env twiggy.db .venv/ frontend/node_modules/ frontend/dist/ agent_integration_source.txt evals/after_fix/results.json
git status --short
git add -- .github/workflows/ci.yml .gitignore .gitattributes .dockerignore Dockerfile README.md docs backend frontend scripts data requirements.txt requirements-dev.txt requirements-postgres.txt .env.example pytest.ini ruff.toml
git add -- evals/after_fix/RESULTS.md evals/security_retest/RESULTS.md
git diff --cached --name-only
```

Review staged files and evaluation reports for credentials, tokens, identifying customer information or secrets before making the repository public. Exclude any private report. If `.env` or DB files were ever committed, simply ignoring them will not remove them from Git history; rotate exposed credentials and clean the history before sharing.

```powershell
git commit -m "Build Twiggy Genie authenticated MCP food-ordering assistant"
git branch -M main
```

Create an empty GitHub repository using your account (do not preinitialize a README into it). Set its actual URL if there is no origin yet:

```powershell
git remote -v
git remote add origin https://github.com/YOUR_USERNAME/twiggy-genie.git
git push -u origin main
```

If origin exists, inspect it before changing anything.

## 3. Container (optional local verification)

Requires Docker Desktop or another Docker-compatible engine. Use the normal existing `.env` file for local-only testing; the Docker command overrides its local database and MCP URL to container paths. Ensure port 8000 is free (stop the local Uvicorn process).

```powershell
docker build -t twiggy-genie:local .
docker volume create twiggy-data
docker run --rm -p 127.0.0.1:8000:8000 --env-file .env -e DATABASE_URL=sqlite:////app/runtime/twiggy.db -e MCP_SERVER_URL=http://127.0.0.1:8000/mcp -e PORT=8000 -v twiggy-data:/app/runtime twiggy-genie:local
```

If the named volume is not writable by the image's non-root user, fix volume permissions for UID 10001 before restarting. Do not switch the application to root to bypass permissions. Then run the smoke command in the second terminal and inspect the web app. No Docker engine was available during the patch's preparation, so perform this check on your machine if possible.

## 4. Public service (suggested Render + Neon)

1. Provision a PostgreSQL database, e.g. Neon. Copy its provider-issued connection string privately. In DATABASE_URL, use the SQLAlchemy psycopg v3 scheme `postgresql+psycopg://`; preserve hostname, port, database name, credentials and TLS query parameters. Use provider-supported TLS validation (prefer verified TLS where supported).
2. In Render, create a Web Service from your actual GitHub repo; select Docker runtime and the repository-root Dockerfile. Set the health check path to /health.
3. Add secret/environment values through the hosting dashboard, not the source tree:

| Variable | Value |
|---|---|
| JWT_SECRET_KEY | Fresh random secret, generated locally |
| GEMINI_API_KEY | Your API key |
| GEMINI_MODEL | gemini-3.5-flash-lite, or a model verified for your account |
| DATABASE_URL | Your private PostgreSQL connection URL with psycopg scheme and TLS options |
| TWIGGY_PUBLIC_HOST | Your exact public DNS hostname without scheme/path/port; can be omitted on Render if RENDER_EXTERNAL_HOSTNAME is populated |
| PORT | Prefer the platform-supplied port |

Leave MCP_SERVER_URL unset on the platform: the startup script derives the internal loopback MCP URL from PORT. Do not point it at the public URL. Use one worker and one service instance. The app will bootstrap schema and seed the catalogue on start.

A local SQLite file on an ephemeral service filesystem will not survive restart/redeploy. Use the external PostgreSQL database or a persistent disk plan. Do not upload the local twiggy.db because it contains development customer data.

4. Start deployment and examine build/startup logs. Wait for a healthy service before sending traffic. No real secrets should appear in logs.
5. Your public URLs will be `https://YOUR_HOST/genie/`, `https://YOUR_HOST/docs`, `https://YOUR_HOST/health`, and `https://YOUR_HOST/mcp`.

Verify with:

```powershell
python -m scripts.smoke_remote --base-url https://YOUR_ACTUAL_HOST
```

This verifies REST health, frontend HTML, unauthenticated rejection, authenticated tool discovery, fresh empty cart and search constraints when results exist. It creates a demo user but does not place an order. Follow with browser demo, actual SSE chat, checkout preview and a simulated order. Also verify a second user cannot see the first user's cart or conversation. Test a restart while retaining the durable database; expect chat memory to reset, not persisted orders.

If an authenticated MCP request returns 421, verify the exact host allowlist and platform Host header; if it returns 403 due to Origin, verify HTTPS origin. Do not disable rebinding protection to fix a configuration mismatch. If the user app can authenticate but Genie cannot call tools, inspect MCP_SERVER_URL (internal loopback + assigned PORT). A successful /health alone does not prove the database, AI or all commerce tools are working.

Provider documentation:
- Render: https://render.com/docs/docker
- Render environment variables: https://render.com/docs/environment-variables
- Render persistent disks: https://render.com/docs/disks
- Neon Python connection: https://neon.com/docs/guides/python
- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk

## 5. Final proof checklist

- Public web URL loads without a local backend; demo profile can send chat.
- Public authenticated Streamable HTTP MCP session initializes and lists all 12 tools.
- Public browser shows live tool traces, current cart and a review screen before checkout.
- Explicit approval places only the verified simulated order; replay does not create another.
- Service restart retains persisted orders in the chosen durable database.
- Submit actual live link, GitHub repository and evaluation evidence. Do not describe the high-value supplemental flow as passing until that case is positively verified.
- Ensure the service stays reachable for the required evaluation period; check your provider's sleep/retention policies and challenge submission rules.
