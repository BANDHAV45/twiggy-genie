import json
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from backend.app.agent.tool_registry import (
    ToolRegistry,
    ToolRegistryError,
)


class ArgumentValidationError(Exception):
    """Raised when model-generated tool arguments are invalid."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class ArgumentValidator:
    """Validate untrusted model-generated MCP tool arguments."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry
        self._validators: dict[str, Draft202012Validator] = {}

    def _get_validator(
        self,
        tool_name: str,
    ) -> Draft202012Validator:
        """Build and cache a validator for an authorized tool."""

        try:
            tool = self._registry.authorize_model_call(tool_name)

        except ToolRegistryError as exc:
            raise ArgumentValidationError(
                "UNAUTHORIZED_TOOL",
                str(exc),
            ) from exc

        if tool_name not in self._validators:
            schema = deepcopy(tool.inputSchema)

            if schema.get("type") != "object":
                raise ArgumentValidationError(
                    "INVALID_TOOL_SCHEMA",
                    f"Invalid object schema for {tool_name}.",
                )

            # Reject parameters not declared by the MCP tool.
            schema["additionalProperties"] = False

            try:
                Draft202012Validator.check_schema(schema)

            except SchemaError as exc:
                raise ArgumentValidationError(
                    "INVALID_TOOL_SCHEMA",
                    f"Invalid JSON Schema for {tool_name}.",
                ) from exc

            self._validators[tool_name] = Draft202012Validator(schema)

        return self._validators[tool_name]

    @staticmethod
    def _validate_json_compatibility(
        arguments: dict[str, Any],
    ) -> None:
        """Reject non-JSON values and non-finite numbers."""

        if not all(isinstance(key, str) for key in arguments):
            raise ArgumentValidationError(
                "INVALID_ARGUMENTS",
                "Argument names must be strings.",
            )

        try:
            json.dumps(arguments, allow_nan=False)

        except (TypeError, ValueError, OverflowError) as exc:
            raise ArgumentValidationError(
                "INVALID_ARGUMENTS",
                "Arguments must contain valid JSON values.",
            ) from exc

    @staticmethod
    def _validate_price(
        name: str,
        value: Any,
    ) -> None:
        """Validate numeric and string-based Decimal prices."""

        if value is None:
            return

        if isinstance(value, bool):
            raise ArgumentValidationError(
                "INVALID_PRICE",
                f"{name} must be a positive monetary value.",
            )

        try:
            amount = Decimal(str(value))

        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ArgumentValidationError(
                "INVALID_PRICE",
                f"{name} must be a valid monetary value.",
            ) from exc

        if not amount.is_finite() or amount <= 0:
            raise ArgumentValidationError(
                "INVALID_PRICE",
                f"{name} must be finite and greater than zero.",
            )

    @staticmethod
    def _validate_quantity(
        arguments: dict[str, Any],
    ) -> None:
        """Preserve the backend's strict integer quantity policy."""

        if "quantity" not in arguments:
            return

        quantity = arguments["quantity"]

        if type(quantity) is not int:
            raise ArgumentValidationError(
                "INVALID_QUANTITY",
                "Quantity must be an integer.",
            )

    def _validate_semantics(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> None:
        """Apply rules beyond individual JSON Schema fields."""

        if tool_name == "search_restaurants":
            min_spice = arguments.get("min_spice", 0)
            max_spice = arguments.get("max_spice", 5)

            if min_spice > max_spice:
                raise ArgumentValidationError(
                    "INVALID_SPICE_RANGE",
                    "min_spice cannot exceed max_spice.",
                )

        for name in ("max_price", "max_total"):
            if name in arguments:
                self._validate_price(
                    name,
                    arguments[name],
                )

        if tool_name in {"add_to_cart", "update_cart"}:
            self._validate_quantity(arguments)

        for name in (
            "dish_id",
            "restaurant_id",
            "order_id",
        ):
            value = arguments.get(name)

            if isinstance(value, str) and not value.strip():
                raise ArgumentValidationError(
                    "INVALID_IDENTIFIER",
                    f"{name} cannot be empty.",
                )

    def validate(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Authorize and validate arguments before execution."""

        validator = self._get_validator(tool_name)

        if arguments is None:
            arguments = {}

        if not isinstance(arguments, dict):
            raise ArgumentValidationError(
                "INVALID_ARGUMENTS",
                "Tool arguments must be a JSON object.",
            )

        self._validate_json_compatibility(arguments)

        errors = sorted(
            validator.iter_errors(arguments),
            key=lambda error: (
                tuple(str(part) for part in error.absolute_path),
                error.message,
            ),
        )

        if errors:
            error = errors[0]

            path = ".".join(str(part) for part in error.absolute_path) or "arguments"

            raise ArgumentValidationError(
                "SCHEMA_VALIDATION_FAILED",
                f"{path}: {error.message}",
            )

        self._validate_semantics(
            tool_name,
            arguments,
        )

        # Return an independent copy without changing values.
        return deepcopy(arguments)
