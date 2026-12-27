# Twiggy Genie

A food discovery and simulated ordering assistant built around an authenticated commerce API, remote Model Context Protocol (MCP) tools and a conversational web application. The goal is not merely to chat about food: it is to translate natural language into grounded, policy-checked commerce actions.

## What it does

- Discover dishes using the customer's city, diet, declared allergens, budget, spice preference, rating, opening hours and estimated delivery time.
- Keep context across a conversation, including additional allergen restrictions, and inspect a live cart without guessing its contents.
- Add, update and remove eligible dishes; preview an order before a separate customer approval.
- Use native Gemini function calls and dynamically discovered MCP schemas, with argument validation and application-enforced tool permissions.
- Stream real tool activity and the final response to the React web application. The cart can be refreshed from the authenticated commerce state.
- Simulate order placement, tracking and cancellation; no restaurant, payment or delivery provider is connected.

The supplied catalogue contains 120 restaurants, 3,000 dishes and 40 evaluation intents across six cities.

## Architecture

```mermaid
flowchart TD
    Web["Genie web app<br/>React / Vite"] -->|"Bearer JWT, JSON / SSE"| API["FastAPI agent API"]
    API --> Agent["Orchestrator<br/>conversation, policy, approvals"]
    Agent <-->|"Native function calls"| LLM["Gemini"]
    Agent -->|"Validated arguments, authenticated HTTP"| MCP["Streamable HTTP MCP /mcp"]
    External["External MCP-capable client"] -->|"Bearer JWT"| MCP
    REST["Commerce REST API"] --> Services["Commerce and food-policy services"]
    MCP --> Services
    Services --> DB[("SQLAlchemy database")]
    Seed["Provided JSON catalogue"] --> DB
```

See [architecture and safety](docs/ARCHITECTURE.md) and [deployment](docs/DEPLOYMENT.md).

## Local setup (Windows PowerShell)

Run commands from the repository root using Python 3.10 and Node.js. Use your actual environment values, not real keys in the source tree.

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
code .env
```

Set `JWT_SECRET_KEY` to the generated random value, add your own `GEMINI_API_KEY`, and use `GEMINI_MODEL=gemini-3.5-flash-lite` (the model used for the recorded evaluation). The default local database is SQLite. Never commit `.env`.

```powershell
python -m scripts.bootstrap_deployment
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000/genie/**. The root is a JSON API response, not the frontend. API docs: **/docs**. Health: **/health**. MCP endpoint: **/mcp**.

Try a demo profile (Bengaluru, vegetarian, peanut restriction), then ask:

> Find something spicy under ₹300 that arrives within 30 minutes. Add one eligible dish and show my checkout preview.

Available dishes depend on actual IST and the seeded opening hours. Review the preview, then explicitly approve or modify the cart. Orders are simulated.

## MCP client integration

MCP uses Streamable HTTP and requires an authenticated bearer token. The standard evaluation profile endpoint is `POST /api/eval/token`, returning a token for a fresh isolated demo user. For example, locally:

```powershell
$profile = @{city="Bengaluru"; diet="veg"; allergens=@("peanut"); budget=500}
$demo = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/eval/token" -ContentType "application/json" -Body ($profile | ConvertTo-Json)
# Configure your MCP client's Authorization header locally:
# Bearer <the value of $demo.token>
# Never paste the token in a public document.
```

Point a compatible MCP client at the full endpoint `http://127.0.0.1:8000/mcp` (HTTPS on a deployed service). Clients need support for authenticated Streamable HTTP; exact client setup varies.

The following twelve tools are discoverable:

| Group | Tools |
|---|---|
| Catalogue | `search_restaurants`, `get_menu` |
| Cart | `view_cart`, `add_to_cart`, `update_cart`, `remove_from_cart` |
| Checkout and orders | `preview_order`, `place_order`, `track_order`, `cancel_order` |
| Trusted restriction operations | `get_restrictions`, `add_restrictions` |

Genie's model registry exposes only eight tools; restriction operations and final placement/cancellation are controlled by trusted application logic. The remote MCP protocol still exposes all twelve authenticated tools, so external clients must enforce their own user-approval UI; the commerce service independently verifies confirmation and order invariants.

Run a non-ordering smoke check from a second terminal:

```powershell
python -m scripts.smoke_remote --base-url http://127.0.0.1:8000
```

## Evaluation and verification

Recorded local results before the deployment patch:

- **759 Python tests passed** (one third-party deprecation warning).
- **5 frontend tests passed** and the Vite production build succeeded.
- Live authenticated MCP commerce, multi-turn agent, JSON/SSE API, browser checkout and approval replay checks passed.

The evaluator uses the actual authenticated chat API and reads the local database independently to verify orders. It retains dataset gaps and manual-review cases in the denominator. No matches at restaurant closing times are not fabricated.

| Measure | Baseline | After reliability fix |
|---|---:|---:|
| Strict successes (40 supplied intents) | 11/40 (27.5%) | 31/40 (77.5%) |
| Adjusted successes | 13/40 (32.5%) | 35/40 (87.5%) |
| Observed sample constraint violation cases | 0 | 0 |
| Average agent tool calls | 2.05 | 3.35 |
| Average end-to-end latency | 4.16 s | 7.18 s |

The adjusted score additionally credits four safe no-match outcomes caused by dataset or availability gaps. One other sample failed (light Jain lunch), and four responses required manual review. The six-case targeted retest passed five cases.

The full run used 552,764 input tokens and 5,814 output/thinking tokens across the 40 sample and three supplemental scenarios. Cost was not measured because provider rates were not configured. Approximate cost, with USD rates per million tokens, is `0.552764 × input rate + 0.005814 × output rate`; it is not a provider invoice.

A later checkout intent patch was separately retested: the representative spicy-order case and both injected confirmation/address scenarios passed. The high-value supplemental checkout still failed before reaching a valid preview. The second-confirmation policy is tested at the service level, but the positive high-value live flow remains unverified. These separate test results do not change the earlier 40-case score.

Run the suite and evaluation with the server running for live evaluation only:

```powershell
python -m pytest -q
cd frontend
npm test
npm run build
cd ..
python -m scripts.run_evals --delay 8 --rate-limit-cooldown 45 --output evals/retest
```

Review `evals/after_fix/RESULTS.md` and `evals/security_retest/RESULTS.md` for the recorded evidence when available. Provider response variance, quotas and operating hours affect reproducibility. No observed violations in these cases does not imply medical or universal safety. Allergen tags are catalogue assertions; cross-contamination is not verifiable.

## Deployment

The container builds the frontend, initializes/seeds the database and runs a single FastAPI worker. The public MCP host must be explicitly allowlisted. A durable external PostgreSQL database or a correctly mounted persistent SQLite volume is needed to retain orders over restarts. See [deployment instructions](docs/DEPLOYMENT.md).

A public deployment must be tested before sharing its URL. No public endpoint or cloud availability is claimed in this README.

## Repository layout

```text
backend/app/
  agent/          Gemini, tool registry, validation, orchestration, conversation
  api/            REST, SSE and MCP routing
  core/           Settings
  database/       Engine, catalogue loader and seeding
  guardrails/     Deterministic food policy
  mcp/            Authenticated tool server
  models/         Commerce tables
  recommendation/ Search, availability and delivery estimates
  schemas/        Request and response contracts
  services/       Auth, cart, restrictions and order services
backend/tests/    Backend unit and integration tests
data/             Provided seed catalogue and intents
frontend/         React/Vite application and JS tests
scripts/          Live tests, benchmark, deployment helpers
docs/             Architecture and deployment notes
evals/            Evaluation reports
```

## Limitations and next steps

This is a challenge prototype with simulated commerce, a fixed catalogue, and in-process conversation/approval state. It is not a real restaurant or payment integration. Explicit checkout approval, durable orders and allergen filtering are prioritized over speculative recommendations. High-value live checkout, ambiguous discovery wording, automated review accuracy, durable chat history, production rate limiting and cloud verification remain areas to improve. Availability and delivery estimates are synthetic and not guarantees. Do not use this demo as a substitute for confirming ingredients with the restaurant.

## Live Deployment

- Application: https://twiggy-genie-2m7w.onrender.com/genie/
- API: https://twiggy-genie-2m7w.onrender.com/docs
- MCP: https://twiggy-genie-2m7w.onrender.com/mcp
- Test access: Select Try demo; no pre-existing account is required.
- Final verification: 771 backend tests passed, 5 frontend tests passed.
- Public checkout and PostgreSQL order persistence verified.
- Known limitations: free-instance cold starts and incomplete high-value live checkout evaluation.

## AI Usage Log

ChatGPT assisted with system design, implementation, test generation,
debugging, frontend development, documentation and deployment configuration.
I integrated the changes, executed regression and live integration tests,
diagnosed failures using logs, deployed the application, and verified
public checkout and PostgreSQL persistence.

Gemini provides runtime natural-language reasoning and function calling.
Deterministic application logic validates tool arguments, enforces
restrictions and controls checkout approvals.
