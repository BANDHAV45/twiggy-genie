# Architecture and safety decisions

## Boundaries

The frontend is a same-origin React application served at /genie/. FastAPI exposes authentication, catalogue, cart, orders and agent APIs. A separate mounted Streamable HTTP handler at /mcp invokes the same commerce services as REST. The agent is an actual authenticated MCP client, not a direct SQL writer. Gemini receives tool declarations built from MCP JSON schemas and a limited customer context; it does not receive bearer tokens or password hashes.

The 12 discovered MCP tools are divided by Genie into eight model-callable tools, two protected order operations and two trusted restriction operations. The argument validator rejects unsupported names, extra arguments and invalid values before execution. Batch execution uses sequential processing, bounded per-iteration and per-turn tool calls, and stops after an uncertain tool outcome. This avoids treating an unknown mutation outcome as safe to retry.

## Request lifecycle

1. Authenticate the customer and enforce conversation ownership.
2. Extract explicit allergen additions deterministically and preserve stored restrictions; ambiguous or unsupported statements require clarification.
3. Read or persist restriction state through trusted MCP calls. A newly conflicting cart item is not secretly deleted.
4. Supply safe customer context and allowed tool schemas to Gemini.
5. Validate proposed calls and inject required restrictions; apply the cart safety gate and intent policy.
6. Execute accepted calls via authenticated Streamable HTTP. Trace status, sanitized arguments and latency. Keep model-visible results separate from sensitive confirmation data.
7. Present a grounded response or a deterministic checkout preview. Do not simulate purchase in the generated text.
8. Accept a separate explicit user approval before placement, check the current cart/version and active confirmation, and use the trusted protected tool. The over-₹2,000 policy calls for a second explicit approval.

SSE carries real tool activity and a final response; the bundled client is not a promise of word-by-word live generation on every response. The cart is independently refreshed from authenticated state.

## Data and commerce invariants

- Tables: users, restaurants, dishes, carts, cart_items, orders, order_items, order_confirmations.
- SQLAlchemy models; unique user cart and unique cart/dish pairs; positive bounded quantities; versioned cart state.
- Restaurants and dishes are seeded from the supplied JSON catalogue. Existing IDs are not duplicated by startup seeding.
- Search excludes other cities, unavailable restaurants, disallowed diets, and overlapping declared allergens. Jain eligibility comes from the catalogue flag, not the assumption that "Jain" is a cuisine. Availability uses IST and handles overnight hours. ETA is a synthetic estimate, not a real logistics feed.
- Cart writes recheck food policy. Additional restrictions are additive. Checkout revalidates cart contents and version, with expiry and consumed-confirmation checks.
- A single restaurant per cart avoids pretending that cross-restaurant delivery is supported.
- Order state is persisted in the commerce database. Status is simulated. No real money, payment method or delivery is involved.

## Threat model and evidence

| Risk | Control / current boundary |
|---|---|
| Unauthorized access | Bearer authentication and customer ownership checks on REST and MCP |
| Cross-user disclosure | Per-user carts, orders, conversations and restrictions |
| Tool hallucinations | Explicit registry, JSON Schema validation, server-side request validation |
| Catalogue prompt injection | Treat catalogue data as data; separate protected operations from model access |
| Removal of allergens | Additive restrictions, clarification, persisted cart conflicts and checkout gate |
| Premature or replayed order | Application-managed approval, cart version, expiry, consumed confirmation, separate trusted placement |
| Uncertain mutation outcomes | Stop unsafe batch continuation; inspect cart/orders rather than blindly retry |
| DNS rebinding | Explicit host/origin allowlists for Streamable HTTP, no global disable |
| Secret exposure | Environment variables, redacted traces, no database or token in Git |

The authenticated remote MCP tools support other clients; they do not know the external application's real user interface. A trusted external client must obtain genuine user approvals, rather than setting confirmation booleans automatically. The commerce checks verify server-side invariants but cannot attest to what a separate external UI showed.

Evaluator evidence is limited to test cases: baseline 11/40 strict, updated 31/40 strict and 35/40 adjusted; zero observed sample constraint violations. Later injected confirmation/address tests passed, but the live high-value supplemental checkout did not reach a valid preview. No absolute safety or medical guarantee follows. See the evaluation reports.

## Deployment design

One ASGI process keeps in-memory conversation and pending approval state coherent; its internal MCP client connects to the same HTTP port over loopback. On restart, in-memory chats and pending conversation approvals are lost; durable state depends on the database. Do not add workers or replicas until conversation state and concurrency are externalized. The public host allowlist contains only the intended HTTPS origin and the local loopback hosts. The normal browser UI is same-origin. No global CORS or DNS-rebinding override is enabled.

Use a provider-managed durable PostgreSQL database for public deployments, or a persistent SQLite volume with a single instance. Startup registers all ORM models, then creates missing tables and inserts missing catalogue IDs. This is a bootstrap, not a migration framework. Use dedicated migration tooling for future schema changes. Public demo token issuance and model use need production abuse controls and quotas before open-ended use.

## AI engineering tradeoffs

Natural-language intent and argument generation benefit from the model; permission checks, allergy state, cart validation, money, quantities, confirmation and persistence remain in the application. Dynamic schema descriptions and validation were added after live function calling generated a spice value of 30 on a 0–5 scale. Normalization was added after "spicy" was incorrectly used as a literal dish-name filter. Pacing and reliability changes improved live benchmark completion; exact cause of earlier quick failures was not independently established. These are examples of observed failures and measurable fixes, not an assertion that the model is deterministic.
