from copy import deepcopy

from google.genai import types
from mcp.types import Tool

MODEL_CALLABLE_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "view_cart",
        "add_to_cart",
        "update_cart",
        "remove_from_cart",
        "preview_order",
        "track_order",
    }
)

PROTECTED_TOOLS = frozenset(
    {
        "place_order",
        "cancel_order",
    }
)

TRUSTED_APPLICATION_TOOLS = frozenset({"get_restrictions", "add_restrictions"})

REQUIRED_TOOLS = MODEL_CALLABLE_TOOLS | PROTECTED_TOOLS | TRUSTED_APPLICATION_TOOLS


class ToolRegistryError(Exception):
    """Raised when tool registration or authorization fails."""


class ToolRegistry:
    """Manage MCP tools and Gemini function declarations."""

    def __init__(self, tools: list[Tool]) -> None:
        self._tools: dict[str, Tool] = {}

        for tool in tools:
            if tool.name in self._tools:
                raise ToolRegistryError(f"Duplicate tool detected: {tool.name}")

            self._tools[tool.name] = tool

        missing = REQUIRED_TOOLS - self._tools.keys()

        if missing:
            raise ToolRegistryError(f"Required MCP tools missing: {sorted(missing)}")

    def get_tool(self, name: str) -> Tool:
        """Retrieve a registered MCP tool."""

        if name not in self._tools:
            raise ToolRegistryError(f"Unknown MCP tool: {name}")

        return self._tools[name]

    def is_model_callable(self, name: str) -> bool:
        """Check whether the model may propose this tool."""

        return name in self._tools and name in MODEL_CALLABLE_TOOLS

    def is_protected(self, name: str) -> bool:
        """Check whether a tool requires application approval."""

        return name in self._tools and name in PROTECTED_TOOLS

    def is_trusted_application_tool(self, name: str) -> bool:
        """Check whether a tool is reserved for application control."""

        return name in self._tools and name in TRUSTED_APPLICATION_TOOLS

    def get_trusted_application_tool_names(self) -> list[str]:
        """Return registered application-only restriction tools."""

        return sorted(
            name for name in self._tools if self.is_trusted_application_tool(name)
        )

    def authorize_model_call(self, name: str) -> Tool:
        """Reject protected and unapproved model tool calls."""

        tool = self.get_tool(name)

        if self.is_protected(name):
            raise ToolRegistryError(f"Tool requires explicit human approval: {name}")

        if self.is_trusted_application_tool(name):
            raise ToolRegistryError(
                f"Tool requires trusted application control: {name}"
            )

        if not self.is_model_callable(name):
            raise ToolRegistryError(f"Tool is not available to the model: {name}")

        return tool

    def get_model_tool_names(self) -> list[str]:
        """Return approved model-callable tool names."""

        return sorted(name for name in self._tools if self.is_model_callable(name))

    def get_protected_tool_names(self) -> list[str]:
        """Return application-controlled tool names."""

        return sorted(name for name in self._tools if self.is_protected(name))

    def build_function_declarations(
        self,
    ) -> list[types.FunctionDeclaration]:
        """Convert approved MCP tools into Gemini declarations."""

        declarations: list[types.FunctionDeclaration] = []

        for name in self.get_model_tool_names():
            tool = self.authorize_model_call(name)

            schema = deepcopy(tool.inputSchema)

            if schema.get("type") != "object":
                raise ToolRegistryError(f"Invalid input schema for tool: {name}")

            declaration = types.FunctionDeclaration(
                name=tool.name,
                description=tool.description or tool.name,
                parameters_json_schema=schema,
            )

            declarations.append(declaration)

        return declarations

    def build_gemini_tools(self) -> list[types.Tool]:
        """Build the tool configuration supplied to Gemini."""

        declarations = self.build_function_declarations()

        return [
            types.Tool(
                function_declarations=declarations,
            )
        ]
