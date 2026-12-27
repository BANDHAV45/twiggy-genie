"""Apply a narrow patch to the existing orchestrator; preserve local fixes."""
import ast
from datetime import datetime
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
IMPORT = '''from backend.app.agent.intent_normalization import (
    ModelExecutionError,
    explicit_get_me_meal,
    generate_with_backoff,
    get_me_browsing,
    meal_order_quantity,
    normalize_catalogue_search,
)
'''

def once(source, key, replacement):
    if source.count(key) != 1:
        raise RuntimeError(f"Could not safely patch marker {key!r}; no existing file changed.")
    return source.replace(key, replacement, 1)


def inject_function_start(source, name, addition):
    tree = ast.parse(source)
    matches = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one {name} function; no existing file changed.")
    first = matches[0].body[0]
    lines = source.splitlines(keepends=True)
    lines[first.lineno - 1:first.lineno - 1] = [addition]
    return "".join(lines)


def add_before_budget_gate(source):
    tree = ast.parse(source)
    method = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)
                  and n.name == "_execute_model_tool")
    target_test = ast.parse('name in {"search_restaurants", "get_menu"} and turn.state.budget is not None',
                            mode="eval").body
    matches = [n for n in method.body if isinstance(n, ast.If)
               and ast.dump(n.test) == ast.dump(target_test)]
    if len(matches) != 1:
        raise RuntimeError("Could not locate price guard; no existing file changed.")
    lines = source.splitlines(keepends=True)
    lines[matches[0].lineno - 1:matches[0].lineno - 1] = [
        '        if name == "search_restaurants":\n'
        '            prepared = normalize_catalogue_search(prepared, turn.state.diet_preference)\n'
    ]
    return "".join(lines)


def transform(source):
    if "from backend.app.agent.intent_normalization import (" in source:
        return source
    source = once(source, "from backend.app.agent.llm_client import GeminiLLMClient",
                  IMPORT + "from backend.app.agent.llm_client import GeminiLLMClient")
    source = inject_function_start(
        source, "wants_checkout",
        "    if meal_order_quantity(message) is not None or explicit_get_me_meal(message):\n"
        "        return True\n",
    )
    source = inject_function_start(
        source, "permits_mutation",
        "    if get_me_browsing(message):\n"
        "        return False\n",
    )
    source = once(source, "return bool(MUTATION_PATTERN.search(message))",
                  "return bool(MUTATION_PATTERN.search(message) or meal_order_quantity(message) is not None)")
    source = once(source, "not ADD_PATTERN.search(turn.text)",
                  "not (ADD_PATTERN.search(turn.text) or meal_order_quantity(turn.text) is not None)")
    source = add_before_budget_gate(source)
    marker = "\n        if name in MUTATION_TOOLS:\n"
    source = once(source, marker, marker +
                  '            if name == "add_to_cart":\n'
                  '                requested = meal_order_quantity(turn.text)\n'
                  '                if requested is not None:\n'
                  '                    if turn.changed_cart:\n'
                  '                        return self._deny(turn, name, args, "REQUESTED_QUANTITY_ALREADY_PREPARED")\n'
                  '                    prepared["quantity"] = requested\n')
    source = once(source, '"For ambiguous preferences ask exactly one question. "',
                  '"For ambiguous preferences ask exactly one question. "\n'
                  '                    "Query is for literal dish names, not meal words, dietary labels or allergies. "\n'
                  '                    "Use cuisine Desserts for a dessert request. Jain is a diet, not a cuisine. "\n'
                  '                    "Do not invent nutritional properties; light is a preference only. "\n'
                  '                    "A named dish for N people requests N portions, not just a list of options. "\n'
                  '                    "If checkout and mutation are authorized, prepare the cart and preview. "')
    source = once(source, "response = await llm.generate(",
                  "response = await generate_with_backoff(\n"
                  "                    llm, on_retry=lambda: setattr(turn.metrics, 'llm_calls', turn.metrics.llm_calls + 1),")
    source = once(source, 'status, error = "failed", "AGENT_EXECUTION_ERROR"',
                  'status, error = "failed", (exc.code if isinstance(exc, ModelExecutionError) else "AGENT_EXECUTION_ERROR")')
    compile(source, "<orchestrator>", "exec")
    return source


def transform_evals(source):
    if '"--rate-limit-cooldown"' in source:
        return source
    source = once(source, '"metrics": metrics, "approval_stage": data.get("approval_stage")})',
                  '"metrics": metrics, "approval_stage": data.get("approval_stage"), "error_code": data.get("error_code")})')
    source = once(source, 'case.verdict, case.reason = "fail", "Agent execution did not complete"',
        'code = first.get("error_code") or "UNKNOWN_AGENT_ERROR"\n'
        '            case.verdict = "error" if code in {"MODEL_RATE_LIMITED", "MODEL_AUTH_ERROR", "MODEL_UNAVAILABLE"} else "fail"\n'
        '            case.reason = f"Agent execution did not complete: {code}"')
    source = once(source, 'parser.add_argument("--limit", type=int, default=40)',
        'parser.add_argument("--limit", type=int, default=40)\n'
        '    parser.add_argument("--delay", type=float, default=8, help="Seconds between evaluation scenarios.")\n'
        '    parser.add_argument("--rate-limit-cooldown", type=float, default=45, help="Extra pause after a provider rate limit.")')
    source = once(source, '    if args.limit < 1:', '    if args.delay < 0 or args.rate_limit_cooldown < 0:\n'
                  '        parser.error("Delay and cooldown must be nonnegative.")\n'
                  '    if args.limit < 1:')
    source = once(source, '        for intent, spec in jobs:',
                  '        for index, (intent, spec) in enumerate(jobs):')
    source = once(source, '            save_report(args.output, results, rates, started, settings.GEMINI_MODEL)',
        '            save_report(args.output, results, rates, started, settings.GEMINI_MODEL)\n'
        '            if any(t.get("error_code") == "MODEL_AUTH_ERROR" for t in result.turns):\n'
        '                print("Provider authentication failed; stopping with a partial report.", flush=True)\n'
        '                break\n'
        '            if index + 1 < len(jobs):\n'
        '                cooldown = args.rate_limit_cooldown if any(\n'
        '                    t.get("error_code") == "MODEL_RATE_LIMITED" for t in result.turns\n'
        '                ) else 0\n'
        '                pause = args.delay + cooldown\n'
        '                if pause:\n'
        '                    print(f"  Pacing next scenario: {pause:g}s", flush=True)\n'
        '                    time.sleep(pause)')
    compile(source, "<run_evals>", "exec")
    return source


def main():
    paths = [ROOT / "backend/app/agent/orchestrator.py", ROOT / "scripts/run_evals.py"]
    originals = [p.read_text(encoding="utf-8-sig") for p in paths]
    updated = [transform(originals[0]), transform_evals(originals[1])]
    if updated == originals:
        print("Reliability fix already installed.")
        return
    backup = ROOT.parent / f"twiggy-reliability-backup-{datetime.now():%Y%m%d-%H%M%S}"
    backup.mkdir(parents=True, exist_ok=False)
    for path in paths:
        shutil.copy2(path, backup / path.name)
    for path, old, new in zip(paths, originals, updated):
        if new != old:
            path.write_text(new, encoding="utf-8")
    print("Reliability and benchmark pacing installed; backup:", backup)


if __name__ == "__main__":
    main()
