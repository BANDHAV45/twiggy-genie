from dataclasses import dataclass
from typing import Any

from backend.app.agent.cart_safety import (
    CartSafetyState,
    CartSafetyStatus,
)

KNOWN_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "view_cart",
        "add_to_cart",
        "update_cart",
        "remove_from_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
        "get_restrictions",
        "add_restrictions",
    }
)

INDEPENDENT_READ_TOOLS = frozenset(
    {
        "view_cart",
        "track_order",
        "get_restrictions",
    }
)

RECOMMENDATION_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
    }
)


@dataclass(frozen=True)
class CartSafetyDecision:
    """Deterministic decision for a requested operation."""

    allowed: bool
    error_code: str | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a serializable decision."""

        return {
            "allowed": self.allowed,
            "error_code": self.error_code,
            "message": self.message,
        }


class CartSafetyGate:
    """Enforce cart safety independently of the LLM."""

    @staticmethod
    def allow() -> CartSafetyDecision:
        return CartSafetyDecision(allowed=True)

    @staticmethod
    def deny(
        code: str,
        message: str,
    ) -> CartSafetyDecision:
        return CartSafetyDecision(
            allowed=False,
            error_code=code,
            message=message,
        )

    def evaluate(
        self,
        state: CartSafetyState,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        user_authorized: bool = False,
        trusted_application: bool = False,
        current_quantity: int | None = None,
    ) -> CartSafetyDecision:
        """Evaluate safety before dispatching a tool."""

        if not isinstance(tool_name, str) or tool_name not in KNOWN_TOOLS:
            return self.deny(
                "UNKNOWN_TOOL",
                "The requested operation is not recognized.",
            )

        if arguments is None:
            arguments = {}

        if not isinstance(arguments, dict):
            return self.deny(
                "INVALID_TOOL_ARGUMENTS",
                "Tool arguments must be a dictionary.",
            )

        if tool_name in INDEPENDENT_READ_TOOLS:
            return self.allow()

        # Only trusted application logic may persist
        # restrictions extracted from customer messages.

        if tool_name == "add_restrictions":
            if trusted_application is not True:
                return self.deny(
                    "TRUSTED_APPLICATION_REQUIRED",
                    "Restriction updates require trusted execution.",
                )

            return self.allow()

        # Cancelling an existing order does not introduce
        # a new allergen exposure.

        if tool_name == "cancel_order":
            if user_authorized is not True:
                return self.deny(
                    "USER_AUTHORIZATION_REQUIRED",
                    "Order cancellation requires authorization.",
                )

            return self.allow()

        # Removing an item is permitted even when the
        # current allergen state cannot be verified.

        if tool_name == "remove_from_cart":
            if user_authorized is not True:
                return self.deny(
                    "USER_AUTHORIZATION_REQUIRED",
                    "Removing a cart item requires authorization.",
                )

            return self.allow()

        # Fail closed when restriction state is unknown.

        if not isinstance(state, CartSafetyState) or not state.is_verified:
            return self.deny(
                "CART_SAFETY_UNKNOWN",
                "Cart restrictions must be verified first.",
            )

        # Recommendations remain available when a known
        # cart conflict exists.

        if tool_name in RECOMMENDATION_TOOLS:
            return self.allow()

        # Quantity changes need additional validation.

        if tool_name == "update_cart":
            return self.evaluate_quantity_update(
                state=state,
                arguments=arguments,
                current_quantity=current_quantity,
                user_authorized=user_authorized,
            )

        # Do not allow further additions or checkout
        # while known allergen conflicts remain.

        if state.status == CartSafetyStatus.CONFLICTED:
            return self.deny(
                "CART_ALLERGEN_CONFLICT",
                "Resolve conflicting cart items before proceeding.",
            )

        if state.status != CartSafetyStatus.SAFE:
            return self.deny(
                "CART_SAFETY_UNKNOWN",
                "Cart safety could not be established.",
            )

        # Explicit human approval is required for checkout.
        # Combined condition resolves Ruff SIM102.

        if tool_name == "place_order" and user_authorized is not True:
            return self.deny(
                "USER_AUTHORIZATION_REQUIRED",
                "Order placement requires explicit approval.",
            )

        return self.allow()

    def evaluate_quantity_update(
        self,
        *,
        state: CartSafetyState,
        arguments: dict[str, Any],
        current_quantity: int | None,
        user_authorized: bool,
    ) -> CartSafetyDecision:
        """Validate quantity changes against cart safety."""

        dish_id = arguments.get("dish_id")
        quantity = arguments.get("quantity")

        if not isinstance(dish_id, str) or not dish_id.strip():
            return self.deny(
                "INVALID_DISH_ID",
                "A valid dish identifier is required.",
            )

        if type(quantity) is not int or not 0 <= quantity <= 99:
            return self.deny(
                "INVALID_QUANTITY",
                "Quantity must be an integer from 0 to 99.",
            )

        if user_authorized is not True:
            return self.deny(
                "USER_AUTHORIZATION_REQUIRED",
                "Cart quantity changes require authorization.",
            )

        if quantity == 0:
            return self.allow()

        if state.status == CartSafetyStatus.SAFE:
            return self.allow()

        if state.status != CartSafetyStatus.CONFLICTED:
            return self.deny(
                "CART_SAFETY_UNKNOWN",
                "Cart safety could not be established.",
            )

        # Never trust a quantity supplied by the model.
        # The caller must obtain it from the current cart.

        if type(current_quantity) is not int or not 1 <= current_quantity <= 99:
            return self.deny(
                "CURRENT_QUANTITY_REQUIRED",
                "Current cart quantity must be verified.",
            )

        if quantity > current_quantity:
            return self.deny(
                "CART_ALLERGEN_CONFLICT",
                "Item quantities cannot increase while allergen conflicts remain.",
            )

        return self.allow()
