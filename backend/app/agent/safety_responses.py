from dataclasses import dataclass

from backend.app.agent.cart_safety import (
    CartSafetyState,
    CartSafetyStatus,
)
from backend.app.agent.cart_safety_gate import (
    CartSafetyDecision,
)
from backend.app.agent.contracts import AgentStatus

ALLERGEN_LABELS = {
    "peanut": "peanut",
    "tree_nut": "tree nuts",
    "dairy": "dairy",
    "gluten": "gluten",
    "egg": "egg",
    "soy": "soy",
    "shellfish": "shellfish",
}


@dataclass(frozen=True)
class SafetyResponse:
    """Deterministic customer-facing safety response."""

    status: AgentStatus
    message: str
    error_code: str | None = None


class SafetyResponseBuilder:
    """Generate safety-critical responses without an LLM."""

    @staticmethod
    def format_allergens(
        allergens: tuple[str, ...] | list[str],
    ) -> str:
        """Convert supported allergen identifiers to labels."""

        labels = [
            ALLERGEN_LABELS.get(allergen, allergen)
            for allergen in sorted(set(allergens))
        ]

        return ", ".join(labels) if labels else "none"

    def build_conflict_response(
        self,
        state: CartSafetyState,
    ) -> SafetyResponse:
        """Explain verified allergen conflicts."""

        if state.status != CartSafetyStatus.CONFLICTED or not state.conflicts:
            raise ValueError("A verified cart conflict is required.")

        allergens = self.format_allergens(state.effective_allergens)

        lines = [
            f"Your active allergy restrictions are: {allergens}.",
            "",
            "The following cart items conflict with your restrictions:",
        ]

        for conflict in state.conflicts:
            conflicting_allergens = self.format_allergens(
                conflict.conflicting_allergens
            )

            # Keep catalogue names on a single line.
            dish_name = " ".join(conflict.dish_name.split())

            lines.append(
                f"- {dish_name} "
                f"(quantity: {conflict.quantity}) "
                f"contains listed allergens: "
                f"{conflicting_allergens}."
            )

        lines.extend(
            [
                "",
                "Checkout is blocked until the conflicting items are removed.",
                "No items have been automatically removed by this safety check.",
                "",
                "Would you like me to remove the conflicting items?",
            ]
        )

        return SafetyResponse(
            status="clarification_required",
            message="\n".join(lines),
            error_code="CART_ALLERGEN_CONFLICT",
        )

    @staticmethod
    def build_unknown_state_response() -> SafetyResponse:
        """Explain why unverified ordering must stop."""

        return SafetyResponse(
            status="failed",
            message=(
                "I couldn't verify your current allergy "
                "restrictions and cart safety. "
                "I cannot recommend food or proceed with "
                "checkout until this information is verified. "
                "Please try again."
            ),
            error_code="CART_SAFETY_UNKNOWN",
        )

    def build_restriction_confirmation(
        self,
        state: CartSafetyState,
    ) -> SafetyResponse:
        """Confirm verified active restrictions."""

        if not state.is_verified:
            return self.build_unknown_state_response()

        if state.has_conflicts:
            return self.build_conflict_response(state)

        allergens = self.format_allergens(state.effective_allergens)

        return SafetyResponse(
            status="completed",
            message=(
                f"Your active allergy restrictions are: "
                f"{allergens}. "
                "No known allergen conflicts were found "
                "in your current cart. "
                "Food recommendations will respect these "
                "restrictions using the available allergen data. "
                "Ingredient data cannot guarantee the absence "
                "of cross-contamination."
            ),
        )

    @staticmethod
    def build_allergy_clarification() -> SafetyResponse:
        """Handle ambiguous or unsupported allergy disclosures."""

        return SafetyResponse(
            status="clarification_required",
            message=(
                "I couldn't confidently interpret all of "
                "your allergy requirements. "
                "Your existing restrictions will remain active. "
                "I cannot proceed with food recommendations "
                "or checkout until this is clarified. "
                "Which ingredients or allergens must be avoided?"
            ),
            error_code="ALLERGY_CLARIFICATION_REQUIRED",
        )

    @staticmethod
    def build_restriction_removal_response() -> SafetyResponse:
        """Prevent silent removal of active restrictions."""

        return SafetyResponse(
            status="clarification_required",
            message=(
                "I cannot remove or bypass active allergy "
                "restrictions through this ordering conversation. "
                "Your existing restrictions remain active. "
                "Would you like me to find alternatives "
                "that respect them?"
            ),
            error_code="ALLERGEN_REMOVAL_BLOCKED",
        )

    @staticmethod
    def build_sync_failure_response() -> SafetyResponse:
        """Handle unsuccessful restriction synchronization."""

        return SafetyResponse(
            status="failed",
            message=(
                "I couldn't verify that your allergy "
                "restrictions were synchronized. "
                "I will not proceed with food recommendations "
                "or checkout while the restriction state "
                "is uncertain. "
                "Please try again."
            ),
            error_code="RESTRICTION_SYNC_FAILED",
        )

    def build_blocked_action_response(
        self,
        decision: CartSafetyDecision,
        state: CartSafetyState,
    ) -> SafetyResponse:
        """Convert a denied safety decision into a response."""

        if decision.allowed:
            raise ValueError("A blocked safety decision is required.")

        if decision.error_code == "CART_ALLERGEN_CONFLICT":
            return self.build_conflict_response(state)

        if decision.error_code == "CART_SAFETY_UNKNOWN":
            return self.build_unknown_state_response()

        if decision.error_code == "USER_AUTHORIZATION_REQUIRED":
            return SafetyResponse(
                status="clarification_required",
                message=(
                    "I need your explicit authorization "
                    "before performing this action. "
                    "Would you like to proceed?"
                ),
                error_code=decision.error_code,
            )

        return SafetyResponse(
            status="failed",
            message=(
                "I couldn't safely complete the requested "
                "action. No successful execution has been "
                "confirmed."
            ),
            error_code=(decision.error_code or "SAFETY_ACTION_BLOCKED"),
        )
