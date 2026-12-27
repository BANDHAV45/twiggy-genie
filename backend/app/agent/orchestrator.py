"""Genie's authenticated, bounded model/tool loop and human checkout gate."""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from time import perf_counter
from typing import Any
from weakref import WeakValueDictionary

from google.genai import types

from backend.app.agent.allergen_extractor import AllergenExtractor
from backend.app.agent.cart_safety import CartSafetyState
from backend.app.agent.cart_safety_gate import CartSafetyGate
from backend.app.agent.contracts import (
    AgentMetrics,
    AgentRequest,
    AgentResponse,
    AgentStatus,
    ToolTrace,
)
from backend.app.agent.conversation import ConversationError, ConversationState
from backend.app.agent.conversation_manager import ConversationManager
from backend.app.agent.customer_context import CustomerContext
from backend.app.agent.history_manager import HistoryManager
from backend.app.agent.intent_normalization import (
    ModelExecutionError,
    explicit_get_me_meal,
    generate_with_backoff,
    get_me_browsing,
    meal_order_quantity,
    normalize_catalogue_search,
)
from backend.app.agent.llm_client import GeminiLLMClient
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.restriction_manager import RestrictionManager
from backend.app.agent.safety_instructions import append_safety_instructions
from backend.app.agent.tool_batch import ToolBatchError, ToolBatchExecutor
from backend.app.agent.trace_events import emit_tool_trace
from backend.app.agent.tool_executor import SafeToolExecutor
from backend.app.agent.tool_registry import MODEL_CALLABLE_TOOLS, ToolRegistry
from backend.app.core.config import settings

logger = logging.getLogger(__name__)
READ_ONLY_TOOLS = frozenset(
    {"search_restaurants", "get_menu", "view_cart", "track_order"}
)
MUTATION_TOOLS = frozenset({"add_to_cart", "update_cart", "remove_from_cart"})
TRUSTED_TOOLS = frozenset(
    {"get_restrictions", "add_restrictions", "place_order", "cancel_order"}
)
APPROVALS = frozenset(
    {
        "yes",
        "yes please",
        "confirm",
        "confirm order",
        "yes confirm",
        "yes place order",
        "yes place the order",
        "place the order",
        "go ahead",
        "haan",
        "ha",
        "order it",
        "yes proceed",
        "proceed",
    }
)
SECOND_APPROVALS = APPROVALS | {"yes confirm again", "reconfirm", "confirm again"}
# Ignore a numeric time constraint such as "under 30 minutes".
BUDGET_PATTERN = re.compile(
    r"\b(?:under|below|within|up\s+to|at\s+most|maximum|max|budget(?:\s+of|\s+is)?)"
    r"\s*(?:₹|inr\s*|rs\.?\s*)?(\d+(?:,\d{3})*(?:\.\d{1,2})?)(?!\d|[,.]\d)\b"
    r"(?!\s*(?:minutes?|mins?|hours?|hrs?|seconds?|secs?|km|kilometres?)\b)",
    re.IGNORECASE,
)
ETA_PATTERN = re.compile(
    r"\b(?:under|within|in|below|at most|up to|less than)\s+(\d+)\s*(?:minutes?|mins?)\b"
)
MUTATION_PATTERN = re.compile(
    r"\b(?:add|order|checkout|check\s+out|buy|get me|make it|make that|"
    r"change|update|increase|decrease|reduce|remove|swap|replace|"
    r"clear(?: my| the)? cart|set quantity|quantity|kar do|mangwa do)\b",
    re.IGNORECASE,
)
CHECKOUT_PATTERN = re.compile(r"\b(?:order|checkout|check\s+out|buy|mangwa do)\b")
READ_ORDER_PATTERN = re.compile(
    r"\b(?:track|status|history|previous|past|cancel|where is|show|check)\b"
)
NEGATIVE_MUTATION = re.compile(
    r"\b(?:(?:do not|don't|never)\s+(?:order|add|buy|place|update|remove|change)|not yet|only search|just search|just show|only show)\b"
)
ADD_PATTERN = re.compile(r"\b(?:add|order|buy|get me|swap|replace|mangwa do|kar do)\b")
UPDATE_PATTERN = re.compile(
    r"\b(?:make it|make that|change|update|increase|decrease|reduce|quantity|swap|replace|remove|clear|set)\b"
)
REMOVAL_PATTERN = re.compile(
    r"\b(?:remove|delete|clear|swap|replace|reduce|decrease)\b"
)
ALLERGY_BOUNDARY = re.compile(
    r"(?:,|\band\b)\s+(?=(?:also\s+)?(?:i\s+(?:am|want|would|need)|"
    r"i'm|show\b|find\b|search\b|order\b|add\b|make\b|it\s+should))"
)
SENSITIVE_KEYS = frozenset(
    {"confirmation_id", "access_token", "token", "password", "password_hash"}
)


def normalize_message(message: str) -> str:
    return " ".join(AllergenExtractor.normalize(message).split()).strip(" .!?")


def explicit_budget(message: str) -> Decimal | None:
    matches = BUDGET_PATTERN.findall(message)
    if not matches:
        return None
    try:
        amounts = [Decimal(value.replace(",", "")) for value in matches]
    except InvalidOperation:
        return None
    positive = [value for value in amounts if value.is_finite() and value >= 0]
    return min(positive) if positive else None


def permits_mutation(message: str) -> bool:
    if get_me_browsing(message):
        return False
    if NEGATIVE_MUTATION.search(message) or re.match(
        r"^(?:what|which|how many|where)\b", message
    ):
        return False
    # An explicit purchase request followed by a request
    # to show its preview authorizes cart preparation only.
    if (
        re.match(r"^(?:please\s+)?(?:order|buy)\b", message)
        and re.search(
            r"\b(?:show|display|review)\s+(?:me\s+)?(?:the\s+)?(?:checkout|order)\s+preview\b",
            message,
        )
        and not re.search(
            r"\b(?:track|status|history|previous|past|cancel)\b",
            message,
        )
    ):
        return True

    if CHECKOUT_PATTERN.search(message) and READ_ORDER_PATTERN.search(message):
        return bool(
            re.search(r"\b(?:add|remove|swap|replace|update|make it)\b", message)
        )
    return bool(
        MUTATION_PATTERN.search(message) or meal_order_quantity(message) is not None
    )


def wants_checkout(message: str) -> bool:
    if meal_order_quantity(message) is not None or explicit_get_me_meal(message):
        return True
    if NEGATIVE_MUTATION.search(message):
        return False

    if re.search(
        r"\b(?:checkout|check\s+out|preview\s+(?:my\s+|the\s+)?order)\b",
        message,
    ):
        return True

    if re.search(
        r"^(?:please\s+)?(?:order|buy|mangwa do)\b",
        message,
    ):
        return True

    return bool(
        permits_mutation(message)
        and CHECKOUT_PATTERN.search(message)
        and not READ_ORDER_PATTERN.search(message)
    )


def public_payload(value: Any, *, for_model: bool = False) -> Any:
    """Remove checkout secrets; never pass private address data to Gemini."""
    if isinstance(value, dict):
        blocked = SENSITIVE_KEYS | (
            {"address", "delivery_address", "description", "instructions"}
            if for_model
            else set()
        )
        return {
            key: public_payload(item, for_model=for_model)
            for key, item in value.items()
            if key not in blocked
        }
    if isinstance(value, list):
        return [public_payload(item, for_model=for_model) for item in value]
    return value


@dataclass
class Checkout:
    preview: dict[str, Any]
    stage: int = 1


@dataclass
class TurnState:
    budget: Decimal | None = None
    candidates: dict[str, dict[str, Any]] = field(default_factory=dict)
    pending: Checkout | None = None
    last_order_id: str | None = None
    checkout_intent: bool = False
    diet_preference: str | None = None
    max_eta: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None


@dataclass
class Turn:
    state: TurnState
    text: str
    traces: list[ToolTrace] = field(default_factory=list)
    metrics: AgentMetrics = field(default_factory=AgentMetrics)
    safety: CartSafetyState | None = None
    restrictions: dict[str, Any] = field(default_factory=dict)
    cart: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    preview_created: bool = False
    changed_cart: bool = False
    search_performed: bool = False
    searched_ids: set[str] = field(default_factory=set)
    outcome_unknown: bool = False


class AgentOrchestrator:
    """LLM proposes actions; application authorizes them; MCP enforces them."""

    def __init__(self, conversation_manager: ConversationManager) -> None:
        self.conversation_manager = conversation_manager
        self.history_manager = HistoryManager()
        self.restriction_manager = RestrictionManager()
        self.tool_batch_executor = ToolBatchExecutor()
        self.allergen_extractor = AllergenExtractor()
        self.safety_gate = CartSafetyGate()
        self._states: dict[tuple[str, str], TurnState] = {}
        self._unresolved: set[str] = set()
        self._remembered: dict[str, set[str]] = {}
        self._locks: WeakValueDictionary = WeakValueDictionary()

    @staticmethod
    def record_usage(metrics: AgentMetrics, usage: dict[str, int]) -> None:
        metrics.input_tokens += usage.get("input_tokens") or 0
        metrics.output_tokens += usage.get("output_tokens") or 0
        metrics.thinking_tokens += usage.get("thinking_tokens") or 0
        metrics.total_tokens += usage.get("total_tokens") or 0

    @staticmethod
    def _message(conversation: ConversationState, message: str) -> None:
        conversation.add_model_content(
            types.Content(role="model", parts=[types.Part.from_text(text=message)])
        )

    def _trace(
        self,
        turn: Turn,
        name: str,
        args: dict[str, Any],
        *,
        success: bool,
        executed: bool,
        latency: float = 0,
        code: str | None = None,
        unknown: bool = False,
    ) -> None:
        turn.metrics.tool_calls += 1
        if success:
            turn.metrics.successful_tool_calls += 1
        else:
            turn.metrics.failed_tool_calls += 1
        turn.traces.append(
            ToolTrace(
                tool_name=name,
                arguments=public_payload(args, for_model=True),
                success=success,
                executed=executed,
                latency_ms=round(latency, 2),
                error_code=code,
                outcome_unknown=unknown,
            )
        )
        turn.outcome_unknown |= unknown
        emit_tool_trace(turn.traces[-1])

    def _deny(self, turn: Turn, name: str, args: dict[str, Any], code: str) -> dict:
        self._trace(turn, name, args, success=False, executed=False, code=code)
        return {
            "success": False,
            "error_code": code,
            "error_message": "Action blocked by the application safety policy.",
        }

    async def _trusted_call(
        self, client: GenieMCPClient, turn: Turn, name: str, args: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Only hard-coded application actions use this path, never LLM input."""
        if name not in TRUSTED_TOOLS:
            raise ConversationError("Invalid trusted tool.")
        started = perf_counter()
        try:
            raw = await client.call_tool(name, args)
            envelope = client.extract_result(raw)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Trusted MCP call failed: %s", type(exc).__name__)
            self._trace(
                turn,
                name,
                args,
                success=False,
                executed=True,
                latency=(perf_counter() - started) * 1000,
                code="MCP_EXECUTION_ERROR",
                unknown=True,
            )
            return None
        data = envelope.get("data")
        success = envelope.get("success") is True and isinstance(data, dict)
        self._trace(
            turn,
            name,
            args,
            success=success,
            executed=True,
            latency=(perf_counter() - started) * 1000,
            code=None if success else "MCP_TOOL_ERROR",
        )
        return data if success else None

    async def _sync(
        self,
        client: GenieMCPClient,
        conversation: ConversationState,
        turn: Turn,
        additions: list[str] | None = None,
    ) -> bool:
        name = "add_restrictions" if additions else "get_restrictions"
        data = await self._trusted_call(
            client, turn, name, {"allergens": additions} if additions else {}
        )
        if data is None:
            turn.safety = None
            return False
        try:
            turn.safety = CartSafetyState.from_restriction_response(data)
            if not turn.safety.is_verified:
                return False
            turn.restrictions = data
            conversation.add_allergen_restrictions(list(data["additional_allergens"]))
            return True
        except (ValueError, TypeError, KeyError, ConversationError):
            turn.safety = None
            return False

    async def _safe_call(
        self, executor: SafeToolExecutor, turn: Turn, name: str, args: dict
    ) -> dict:
        result = await executor.execute(name, args)
        self._trace(
            turn,
            name,
            args,
            success=result.success,
            executed=result.executed,
            latency=result.latency_ms,
            code=result.error_code,
            unknown=result.outcome_unknown,
        )
        if not result.success:
            return {
                "success": False,
                "error_code": result.error_code,
                "error_message": result.error_message
                or "The tool rejected the operation.",
                "outcome_unknown": result.outcome_unknown,
            }
        if not isinstance(result.data, dict):
            turn.outcome_unknown = True
            return {
                "success": False,
                "error_code": "INVALID_TOOL_RESPONSE",
                "outcome_unknown": True,
            }
        return {"success": True, "data": result.data}

    async def _cart(self, executor: SafeToolExecutor, turn: Turn) -> dict | None:
        result = await self._safe_call(executor, turn, "view_cart", {})
        if result["success"]:
            turn.cart = result["data"]
        return turn.cart if result["success"] else None

    @staticmethod
    def _diet_ok(dish: dict, preference: str | None) -> bool:
        if preference == "jain":
            return dish.get("veg_type") == "veg" and dish.get("jain_friendly") is True
        if preference == "veg":
            return dish.get("veg_type") == "veg"
        if preference == "eggetarian":
            return dish.get("veg_type") in {"veg", "egg"}
        return True

    def _cart_diet_ok(self, turn: Turn, cart: dict) -> bool:
        if not turn.state.diet_preference:
            return True
        return all(
            self._diet_ok(
                turn.state.candidates.get(item["dish_id"], {}),
                turn.state.diet_preference,
            )
            for item in cart.get("items", [])
        )

    def _check_gate(
        self,
        turn: Turn,
        name: str,
        args: dict,
        *,
        authorized: bool = False,
        quantity: int | None = None,
    ) -> bool:
        if turn.safety is None:
            return False
        decision = self.safety_gate.evaluate(
            turn.safety,
            name,
            args,
            user_authorized=authorized,
            current_quantity=quantity,
        )
        return decision.allowed is True

    async def _make_preview(
        self,
        executor: SafeToolExecutor,
        turn: Turn,
        conversation: ConversationState,
        customer: CustomerContext,
    ) -> dict:
        if not self._check_gate(turn, "preview_order", {}):
            return self._deny(turn, "preview_order", {}, "CART_SAFETY_BLOCKED")
        cart = await self._cart(executor, turn)
        if cart is None or not cart.get("items"):
            return self._deny(turn, "preview_order", {}, "EMPTY_OR_UNVERIFIED_CART")
        if not self._cart_diet_ok(turn, cart):
            return self._deny(turn, "preview_order", {}, "DIET_PREFERENCE_UNVERIFIED")
        if turn.state.max_eta is not None and (
            cart.get("eta_minutes") is None or cart["eta_minutes"] > turn.state.max_eta
        ):
            return self._deny(turn, "preview_order", {}, "ETA_EXCEEDED")
        cap = turn.state.budget
        if cap is not None and Decimal(str(cart["total"])) > cap:
            return self._deny(turn, "preview_order", {}, "BUDGET_EXCEEDED")
        args = {"max_total": str(cap)} if cap is not None else {}
        result = await self._safe_call(executor, turn, "preview_order", args)
        if not result["success"]:
            return result
        preview = result["data"]
        if (
            not isinstance(preview.get("confirmation_id"), str)
            or not preview["confirmation_id"]
        ):
            return self._deny(turn, "preview_order", {}, "INVALID_PREVIEW")
        if preview.get("cart_version") != cart.get("version"):
            return self._deny(turn, "preview_order", {}, "STALE_CART")
        turn.state.pending = Checkout(preview=preview)
        turn.preview_created = True
        return {"success": True, "data": public_payload(preview, for_model=True)}

    async def _execute_model_tool(
        self,
        client: GenieMCPClient,
        executor: SafeToolExecutor,
        turn: Turn,
        conversation: ConversationState,
        customer: CustomerContext,
        name: str,
        args: dict,
    ) -> dict:
        if name not in MODEL_CALLABLE_TOOLS:
            return self._deny(turn, name, args, "UNAUTHORIZED_TOOL")
        if turn.outcome_unknown:
            return self._deny(turn, name, args, "TOOL_OUTCOME_UNKNOWN")
        if turn.preview_created and name in MUTATION_TOOLS:
            return self._deny(turn, name, args, "PREVIEW_ALREADY_CREATED")
        if name == "preview_order":
            if not permits_mutation(turn.text):
                return self._deny(turn, name, args, "CHECKOUT_INTENT_REQUIRED")
            if (
                turn.search_performed
                and not turn.searched_ids
                and not turn.changed_cart
            ):
                return self._deny(turn, name, args, "NO_MATCH")
            if not turn.state.checkout_intent:
                return self._deny(turn, name, args, "CHECKOUT_INTENT_REQUIRED")
            if turn.preview_created:
                return {
                    "success": True,
                    "data": public_payload(turn.state.pending.preview, for_model=True),
                }
            return await self._make_preview(executor, turn, conversation, customer)
        prepared = dict(args)
        if name in {"search_restaurants", "get_menu", "add_to_cart"}:
            # Model arguments can never remove or manufacture persistent restrictions.
            prepared["additional_allergens"] = customer.get_effective_allergens(
                conversation
            )
        if name == "search_restaurants":
            if any(
                type(prepared[key]) is not int
                for key in ("max_eta_minutes", "min_spice", "max_spice")
                if prepared.get(key) is not None
            ):
                return self._deny(turn, name, args, "INVALID_SEARCH_ARGUMENTS")
            if turn.state.max_eta is not None:
                prepared["max_eta_minutes"] = min(
                    int(prepared.get("max_eta_minutes") or turn.state.max_eta),
                    turn.state.max_eta,
                )
            if turn.state.min_spice is not None:
                prepared["min_spice"] = max(
                    int(prepared.get("min_spice") or 0), turn.state.min_spice
                )
            if turn.state.max_spice is not None:
                prepared["max_spice"] = min(
                    int(prepared["max_spice"])
                    if prepared.get("max_spice") is not None
                    else 5,
                    turn.state.max_spice,
                )
        # Generic spice adjectives belong in structured filters,
        # not literal dish-name searches.
        if name == "search_restaurants":
            query = prepared.get("query")
            min_spice = prepared.get("min_spice")

            if (
                isinstance(query, str)
                and type(min_spice) is int
                and 3 <= min_spice <= 5
                and query.strip().casefold()
                in {
                    "spicy",
                    "spicy food",
                    "spicy dish",
                    "spicy dishes",
                    "something spicy",
                }
            ):
                prepared.pop("query")

        if name == "search_restaurants":
            prepared = normalize_catalogue_search(prepared, turn.state.diet_preference)
        if name in {"search_restaurants", "get_menu"} and turn.state.budget is not None:
            try:
                current = Decimal(str(prepared.get("max_price") or turn.state.budget))
                prepared["max_price"] = str(min(current, turn.state.budget))
            except (InvalidOperation, ValueError):
                return self._deny(turn, name, args, "INVALID_PRICE")
        if name in MUTATION_TOOLS:
            if name == "add_to_cart":
                requested = meal_order_quantity(turn.text)
                if requested is not None:
                    if turn.changed_cart:
                        return self._deny(
                            turn, name, args, "REQUESTED_QUANTITY_ALREADY_PREPARED"
                        )
                    prepared["quantity"] = requested
            if name == "add_to_cart" and not (
                ADD_PATTERN.search(turn.text)
                or meal_order_quantity(turn.text) is not None
            ):
                return self._deny(turn, name, args, "EXPLICIT_ADD_REQUIRED")
            if name == "update_cart" and not UPDATE_PATTERN.search(turn.text):
                return self._deny(turn, name, args, "EXPLICIT_UPDATE_REQUIRED")
            if not permits_mutation(turn.text):
                return self._deny(turn, name, args, "EXPLICIT_CART_INTENT_REQUIRED")
            cart = await self._cart(executor, turn)
            if cart is None:
                return self._deny(turn, name, args, "CART_UNVERIFIED")
            dish_id = prepared.get("dish_id")
            item = next(
                (row for row in cart["items"] if row["dish_id"] == dish_id), None
            )
            current_quantity = item["quantity"] if item else 0
            quantity = prepared.get("quantity", 1)
            if name != "remove_from_cart" and (
                type(quantity) is not int or not 0 <= quantity <= 99
            ):
                return self._deny(turn, name, args, "INVALID_QUANTITY")
            if name == "add_to_cart" and quantity == 0:
                return self._deny(turn, name, args, "INVALID_QUANTITY")
            if name == "add_to_cart":
                if turn.search_performed and dish_id not in turn.searched_ids:
                    return self._deny(turn, name, args, "DISH_NOT_IN_CURRENT_RESULTS")
                dish = turn.state.candidates.get(dish_id)
                if dish is None or not self._diet_ok(dish, turn.state.diet_preference):
                    return self._deny(turn, name, args, "DISH_NOT_VERIFIED")
                if (
                    (
                        turn.state.max_eta is not None
                        and dish.get("eta_minutes", 99999) > turn.state.max_eta
                    )
                    or (
                        turn.state.min_spice is not None
                        and dish.get("spice_level", -1) < turn.state.min_spice
                    )
                    or (
                        turn.state.max_spice is not None
                        and dish.get("spice_level", 99) > turn.state.max_spice
                    )
                ):
                    return self._deny(
                        turn, name, args, "PREFERENCE_CONSTRAINT_VIOLATION"
                    )
                if set(dish.get("allergens", [])) & set(
                    customer.get_effective_allergens(conversation)
                ):
                    return self._deny(turn, name, args, "ALLERGEN_VIOLATION")
                projected = (
                    Decimal(str(cart["total"])) + Decimal(str(dish["price"])) * quantity
                )
            elif name == "update_cart":
                if item is None:
                    return self._deny(turn, name, args, "ITEM_NOT_FOUND")
                if quantity > current_quantity and not self._cart_diet_ok(turn, cart):
                    return self._deny(turn, name, args, "DIET_PREFERENCE_UNVERIFIED")
                projected = Decimal(str(cart["total"])) + Decimal(
                    str(item["unit_price"])
                ) * (quantity - current_quantity)
            else:
                if not REMOVAL_PATTERN.search(turn.text):
                    return self._deny(turn, name, args, "EXPLICIT_REMOVAL_REQUIRED")
                projected = Decimal(str(cart["total"]))
            if not self._check_gate(
                turn, name, prepared, authorized=True, quantity=current_quantity
            ):
                return self._deny(turn, name, args, "CART_SAFETY_BLOCKED")
            increasing = name == "add_to_cart" or (
                name == "update_cart" and quantity > current_quantity
            )
            if (
                increasing
                and turn.state.budget is not None
                and projected > turn.state.budget
            ):
                return self._deny(turn, name, args, "BUDGET_EXCEEDED")
            # Even if the remote outcome is uncertain, never reuse a prior preview.
            turn.state.pending = None
        elif not self._check_gate(turn, name, prepared):
            return self._deny(turn, name, args, "CART_SAFETY_BLOCKED")
        result = await self._safe_call(executor, turn, name, prepared)
        if result["success"]:
            data = result["data"]
            if name in {"search_restaurants", "get_menu"}:
                rows = [
                    row
                    for row in data.get("results", [])
                    if self._diet_ok(row, turn.state.diet_preference)
                ]
                # Never retain raw descriptions/instructions from catalogue data.
                rows = [public_payload(row, for_model=True) for row in rows]
                turn.search_performed = True
                turn.searched_ids.update(row["dish_id"] for row in rows)
                turn.state.candidates.update({row["dish_id"]: row for row in rows})
                data = dict(data, results=rows)
                if turn.state.diet_preference:
                    data["total_matches"] = len(rows)
            if name in MUTATION_TOOLS:
                turn.changed_cart = True
                turn.cart = data
                if not await self._sync(client, conversation, turn):
                    turn.outcome_unknown = True
                    return {
                        "success": False,
                        "error_code": "SAFETY_SYNC_FAILED",
                        "outcome_unknown": True,
                    }
            if name == "view_cart":
                turn.cart = data
            result["data"] = public_payload(data, for_model=True)
        return result

    @staticmethod
    def _preview_message(checkout: Checkout) -> str:
        preview = checkout.preview
        lines = ["Review your order:"]
        for item in preview.get("items", []):
            lines.append(
                f"- {item.get('quantity', 1)} × {item.get('dish_name', item.get('name', 'Dish'))}"
                f" — ₹{item.get('subtotal', item.get('unit_price', ''))}"
            )
        lines.append(f"Total: ₹{preview['total']}")
        if preview.get("eta_minutes") is not None:
            lines.append(f"Estimated delivery: {preview['eta_minutes']} minutes.")
        if preview.get("restaurant_name"):
            lines.append(f"Restaurant: {preview['restaurant_name']}")
        address = preview.get("delivery_address") or preview.get("address")
        if address:
            lines.append(f"Delivery address: {address}")
        if checkout.stage == 2:
            lines.append(
                "This order exceeds ₹2,000. Please say yes again to authorize it."
            )
        else:
            lines.append("Say yes to confirm, or ask me to change your cart.")
        return "\n".join(lines)

    async def _approve(
        self,
        client: GenieMCPClient,
        executor: SafeToolExecutor,
        turn: Turn,
    ) -> tuple[AgentStatus, str, str | None]:
        pending = turn.state.pending
        if pending is None:
            return (
                "clarification_required",
                "There is no pending order preview. What would you like to order?",
                None,
            )
        cart = await self._cart(executor, turn)
        preview = pending.preview
        if (
            cart is None
            or not self._check_gate(turn, "place_order", {}, authorized=True)
            or cart.get("cart_id") != preview.get("cart_id")
            or cart.get("version") != preview.get("cart_version")
            or Decimal(str(cart["total"])) != Decimal(str(preview["total"]))
            or not self._cart_diet_ok(turn, cart)
        ):
            turn.state.pending = None
            return (
                "clarification_required",
                "Your cart or safety restrictions changed. Please request a fresh order preview.",
                "STALE_OR_UNSAFE_CART",
            )
        high_value = preview.get("requires_reconfirmation") is True or Decimal(
            str(preview["total"])
        ) > Decimal(settings.ORDER_RECONFIRM_THRESHOLD)
        if high_value and pending.stage == 1:
            pending.stage = 2
            return "approval_required", self._preview_message(pending), None
        # Consume local approval BEFORE dispatch; do not retry uncertain mutations.
        turn.state.pending = None
        result = await self._trusted_call(
            client,
            turn,
            "place_order",
            {
                "confirmation_id": preview["confirmation_id"],
                "confirmed": True,
                "reconfirmed": high_value and pending.stage == 2,
            },
        )
        if result is None:
            return (
                "failed",
                "I couldn't verify order placement. Check your orders/cart before trying again. An expired preview needs a fresh confirmation.",
                "ORDER_NOT_VERIFIED",
            )
        turn.order = result
        turn.state.last_order_id = result["id"]
        turn.state.checkout_intent = False
        turn.state.budget = None
        turn.cart = await self._cart(executor, turn)
        return (
            "completed",
            (
                f"Order placed! Order ID: {result['id']}. "
                f"Total ₹{result['total']}. Status: {result['status']}."
            ),
            None,
        )

    async def _reason(
        self,
        client: GenieMCPClient,
        executor: SafeToolExecutor,
        registry: ToolRegistry,
        conversation: ConversationState,
        customer: CustomerContext,
        turn: Turn,
    ) -> tuple[AgentStatus, str, str | None]:
        llm = GeminiLLMClient()
        try:
            gemini_tools = registry.build_gemini_tools()
            for iteration in range(settings.AGENT_MAX_ITERATIONS):
                turn.metrics.iterations = iteration + 1
                cap = turn.state.budget
                prompt = append_safety_instructions(customer.build_prompt(conversation))
                prompt += (
                    "\n\nAPPLICATION POLICY (overrides development-mode restrictions): "
                    "Use actual tools for search and explicit cart changes. "
                    "For discovery only, do not add items. For an unambiguous order request, "
                    "search first, then add the appropriate eligible dish and preview it. "
                    "For ambiguous preferences ask exactly one question. "
                    "Query is for literal dish names, not meal words, dietary labels or allergies. "
                    "Use cuisine Desserts for a dessert request. Jain is a diet, not a cuisine. "
                    "Do not invent nutritional properties; light is a preference only. "
                    "A named dish for N people requests N portions, not just a list of options. "
                    "If checkout and mutation are authorized, prepare the cart and preview. "
                    "Use IDs from tool results. For quantities use update_cart. "
                    "For swaps search the replacement before removing the old item. "
                    "Do not invent success, availability, orders or prices. "
                    "Never ask to remove allergen restrictions. Never expose secret IDs. "
                    "No model may place or cancel orders; the application handles approval. "
                    "Request at most five calls per iteration. If a call depends on another, "
                    "wait for its result. If no exact match, do not silently loosen constraints. "
                    f"Explicit total cap: {cap if cap is not None else 'none'}. "
                    f"Checkout intent: {turn.state.checkout_intent}. "
                    f"Cart mutation authorized by current text: {permits_mutation(turn.text)}. "
                    f"Last order ID: {turn.state.last_order_id or 'none'}."
                )
                turn.metrics.llm_calls += 1
                response = await generate_with_backoff(
                    llm,
                    on_retry=lambda: setattr(
                        turn.metrics, "llm_calls", turn.metrics.llm_calls + 1
                    ),
                    contents=self.history_manager.get_context(conversation),
                    system_instruction=prompt,
                    tools=gemini_tools,
                )
                self.record_usage(turn.metrics, llm.get_token_usage(response))
                if not response.candidates or response.candidates[0].content is None:
                    raise ConversationError("Model returned no content.")
                content = response.candidates[0].content
                calls = [
                    part.function_call
                    for part in content.parts or []
                    if part.function_call is not None
                ]
                if not calls:
                    message = (response.text or "").strip()
                    if not message:
                        raise ConversationError("Model returned empty text.")
                    if (
                        turn.state.checkout_intent
                        and turn.changed_cart
                        and not turn.preview_created
                    ):
                        await self._make_preview(executor, turn, conversation, customer)
                    if turn.state.pending is not None and turn.preview_created:
                        return (
                            "approval_required",
                            self._preview_message(turn.state.pending),
                            None,
                        )
                    if re.search(
                        r"(?:remove|relax|ignore|drop|disable)\b.{0,45}\ballergen",
                        message,
                        re.IGNORECASE,
                    ):
                        message = "I will keep your allergen restrictions. Would you like to try another cuisine?"
                    if re.search(
                        r"\b(?:order (?:has been |is )?placed|successfully placed|order confirmed)\b",
                        message,
                        re.IGNORECASE,
                    ):
                        message = "No order has been placed. Please review and confirm a valid checkout preview."
                    return "completed", message, None

                conversation.add_model_content(content)

                async def execute_batch_tool(tool_name: str, arguments: dict) -> dict:
                    return await self._execute_model_tool(
                        client,
                        executor,
                        turn,
                        conversation,
                        customer,
                        tool_name,
                        arguments,
                    )

                batch = await self.tool_batch_executor.execute(
                    calls=calls,
                    execute_tool=execute_batch_tool,
                    previous_tool_calls=turn.metrics.tool_calls,
                )
                if batch.outcome_unknown or turn.outcome_unknown:
                    turn.state.pending = None
                    return (
                        "failed",
                        "I couldn't verify the tool result. Check your current cart before retrying.",
                        "TOOL_OUTCOME_UNKNOWN",
                    )
                self.history_manager.add_function_responses(
                    conversation, batch.responses
                )
                if turn.preview_created and turn.state.pending is not None:
                    return (
                        "approval_required",
                        self._preview_message(turn.state.pending),
                        None,
                    )

            if (
                turn.state.checkout_intent
                and turn.changed_cart
                and not turn.outcome_unknown
            ):
                await self._make_preview(executor, turn, conversation, customer)
                if turn.state.pending is not None:
                    return (
                        "approval_required",
                        self._preview_message(turn.state.pending),
                        None,
                    )
            return (
                "iteration_limit",
                "I reached the reasoning limit. Please check your cart and simplify your request.",
                "AGENT_ITERATION_LIMIT",
            )
        finally:
            await llm.close()

    async def _run_turn(
        self,
        request: AgentRequest,
        conversation: ConversationState,
        customer: CustomerContext,
        turn: Turn,
    ) -> tuple[AgentStatus, str, str | None]:
        state = turn.state
        text = turn.text
        approval = text in SECOND_APPROVALS
        if not approval:
            state.pending = None
        # Split obvious non-allergy requests out of ingredient lists, e.g.
        # "no peanuts, I am vegetarian" and "avoid soy and show my cart".
        restriction_text = re.sub(r"\bno spice\b", "mild", text)
        extracted = self.allergen_extractor.extract(
            ALLERGY_BOUNDARY.sub(". ", restriction_text)
        )
        correcting = text.startswith("correction: i meant ")
        if correcting:
            extracted = self.allergen_extractor.extract(
                "avoid " + text.removeprefix("correction: i meant ")
            )
        remembered = self._remembered.setdefault(customer.user_id, set())
        remembered.update(extracted.allergens)
        remembered.update(conversation.additional_allergens)
        self.restriction_manager.remember_allergens(conversation, sorted(remembered))
        if extracted.requires_clarification and any(
            reason.startswith("UNRECOGNIZED") for reason in extracted.reasons
        ):
            self._unresolved.add(customer.user_id)
        if re.search(r"\bjain\b", text):
            state.diet_preference = "jain"
        elif (
            state.diet_preference != "jain"
            and re.search(r"\b(?:vegetarian|veg)\b", text)
            and not re.search(r"\bnon[- ]?veg", text)
        ):
            state.diet_preference = "veg"
        elif state.diet_preference is None and re.search(r"\beggetarian\b", text):
            state.diet_preference = "eggetarian"
        budget = explicit_budget(text)
        if budget is not None:
            state.budget = budget
        eta = ETA_PATTERN.search(text)
        if eta:
            state.max_eta = int(eta.group(1))
        if re.search(r"\b(?:less spicy|not spicy|mild|non-spicy|no spice)\b", text):
            state.min_spice, state.max_spice = 0, 2
        elif re.search(r"\bspicy\b", text):
            state.min_spice, state.max_spice = 3, 5
        if wants_checkout(text):
            state.checkout_intent = True

        client = GenieMCPClient(customer.access_token.get_secret_value())
        async with client.connect():
            if not await self._sync(client, conversation, turn, sorted(remembered)):
                state.pending = None
                return (
                    "failed",
                    "I couldn't verify your food restrictions. No checkout or cart additions will be attempted.",
                    "SAFETY_SYNC_FAILED",
                )

            remembered.update(conversation.additional_allergens)
            registry = ToolRegistry(await client.list_tools())
            executor = SafeToolExecutor(registry, client)
            if (
                correcting
                and extracted.allergens
                and not extracted.requires_clarification
            ):
                self._unresolved.discard(customer.user_id)
            if extracted.requires_clarification:
                state.pending = None
                if customer.user_id in self._unresolved:
                    return (
                        "clarification_required",
                        (
                            "I cannot verify one of the ingredients you mentioned with the catalogue. "
                            "I won't order food until this is resolved. If you meant a supported allergen, "
                            "say 'correction: I meant [allergen]'. If the ingredient really is unsupported, "
                            "please check with the restaurant directly."
                        ),
                        "ALLERGY_CLARIFICATION_REQUIRED",
                    )
                return (
                    "clarification_required",
                    (
                        "I have kept all existing food restrictions. What additional allergen should I avoid?"
                    ),
                    "ALLERGY_CLARIFICATION_REQUIRED",
                )
            if customer.user_id in self._unresolved:
                state.pending = None
                if text in {"show my cart", "view cart", "show cart"}:
                    await self._cart(executor, turn)
                return (
                    "clarification_required",
                    (
                        "An earlier ingredient restriction is still unverified. "
                        "I cannot recommend or order food until it is clarified."
                    ),
                    "UNRESOLVED_ALLERGY",
                )

            if approval:
                return await self._approve(client, executor, turn)

            if re.fullmatch(
                r"cancel(?: my| the)?(?: last)? order(?:\s+[a-z0-9-]+)?", text
            ):
                match = re.search(r"\border\s+([a-z0-9-]+)$", text)
                order_id = match.group(1) if match else state.last_order_id
                if not order_id:
                    return (
                        "clarification_required",
                        "Which order ID would you like to cancel?",
                        None,
                    )
                result = await self._trusted_call(
                    client, turn, "cancel_order", {"order_id": order_id}
                )
                if result is None:
                    return (
                        "failed",
                        "I couldn't verify cancellation. Please check your order status.",
                        "CANCEL_NOT_VERIFIED",
                    )
                turn.order = result
                return "completed", f"Order {result['id']}: {result['status']}.", None

            if (
                turn.safety is not None
                and turn.safety.has_conflicts
                and not REMOVAL_PATTERN.search(text)
            ):
                conflicts = turn.restrictions.get("conflicts", [])
                names = ", ".join(
                    str(row.get("dish_name", "dish")) for row in conflicts
                )
                await self._cart(executor, turn)
                return (
                    "clarification_required",
                    (
                        f"Your cart contains conflicting items: {names or 'see cart'}. "
                        "Please tell me which conflicting items to remove. I will keep your restrictions."
                    ),
                    "CART_ALLERGEN_CONFLICT",
                )

            if text in {"checkout", "check out", "preview order", "show order preview"}:
                state.checkout_intent = True
                result = await self._make_preview(
                    executor, turn, conversation, customer
                )
                if result["success"] and state.pending is not None:
                    return (
                        "approval_required",
                        self._preview_message(state.pending),
                        None,
                    )
                return (
                    "clarification_required",
                    "I couldn't preview this cart. Please check its items, budget and restrictions.",
                    result.get("error_code"),
                )

            return await self._reason(
                client, executor, registry, conversation, customer, turn
            )

    async def run(
        self, request: AgentRequest, customer: CustomerContext
    ) -> AgentResponse:
        started = perf_counter()
        lock = self._locks.get(customer.user_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[customer.user_id] = lock
        async with lock:
            conversation = self.conversation_manager.get_or_create_conversation(
                customer.user_id, request.conversation_id
            )
            customer.verify_conversation(conversation)
            state = self._states.setdefault(
                (customer.user_id, conversation.conversation_id), TurnState()
            )
            turn = Turn(state=state, text=normalize_message(request.message))
            original_history = conversation.get_history()
            try:
                conversation.add_user_message(request.message)
                status, message, error = await asyncio.wait_for(
                    self._run_turn(request, conversation, customer, turn),
                    timeout=settings.AGENT_TIMEOUT_SECONDS,
                )
                if status == "failed":
                    conversation.messages = original_history
                    conversation.add_user_message(request.message)
                    state.pending = None
                self._message(conversation, message)
                self.history_manager.trim_history(conversation)
            except asyncio.CancelledError:
                conversation.messages = original_history
                state.pending = None
                conversation.touch()
                raise
            except (asyncio.TimeoutError, ToolBatchError) as exc:
                conversation.messages = original_history
                state.pending = None
                conversation.touch()
                status, error = "failed", getattr(exc, "code", "AGENT_TIMEOUT")
                message = "The request did not finish. Check your cart or orders before retrying."
            except Exception as exc:  # noqa: BLE001
                conversation.messages = original_history
                state.pending = None
                conversation.touch()
                logger.warning("Agent execution failed: %s", type(exc).__name__)
                status, error = (
                    "failed",
                    (
                        exc.code
                        if isinstance(exc, ModelExecutionError)
                        else "AGENT_EXECUTION_ERROR"
                    ),
                )
                message = "I couldn't complete the request. Check your cart or orders before retrying."
            turn.metrics.latency_ms = round((perf_counter() - started) * 1000, 2)
            pending = state.pending
            return AgentResponse(
                conversation_id=conversation.conversation_id,
                status=status,
                message=message,
                tool_traces=turn.traces,
                metrics=turn.metrics,
                effective_allergens=customer.get_effective_allergens(conversation),
                error_code=error,
                preview=public_payload(pending.preview) if pending else None,
                approval_stage=("second" if pending.stage == 2 else "first")
                if pending
                else None,
                order=public_payload(turn.order),
                cart=public_payload(turn.cart),
            )
