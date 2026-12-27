from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import CallToolResult, Tool

from backend.app.core.config import settings


class MCPClientError(Exception):
    """Raised when an MCP client operation fails."""


class GenieMCPClient:
    """Authenticated asynchronous MCP client for Twiggy Genie."""

    def __init__(self, access_token: str) -> None:
        if not access_token.strip():
            raise MCPClientError("An access token is required.")

        self._access_token = access_token
        self._url = settings.MCP_SERVER_URL
        self._session: ClientSession | None = None

    @asynccontextmanager
    async def connect(self) -> AsyncIterator["GenieMCPClient"]:
        """Open an authenticated MCP session."""

        if self._session is not None:
            raise MCPClientError("MCP session is already connected.")

        headers = {
            "Authorization": f"Bearer {self._access_token}",
        }

        async with (
            streamablehttp_client(
                self._url,
                headers=headers,
            ) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            self._session = session

            try:
                yield self
            finally:
                self._session = None

    def _require_session(self) -> ClientSession:
        """Return the active session or reject the operation."""

        if self._session is None:
            raise MCPClientError("MCP session is not connected.")

        return self._session

    async def list_tools(self) -> list[Tool]:
        """Discover all tools exposed by the MCP server."""

        session = self._require_session()
        tools: list[Tool] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()

        while True:
            response = await session.list_tools(cursor=cursor)
            tools.extend(response.tools)

            cursor = response.nextCursor

            if cursor is None:
                return tools

            if cursor in seen_cursors:
                raise MCPClientError("Repeated MCP pagination cursor.")

            seen_cursors.add(cursor)

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> CallToolResult:
        """Execute an MCP tool and preserve its raw result."""

        session = self._require_session()

        return await session.call_tool(
            name=name,
            arguments=arguments or {},
        )

    @staticmethod
    def extract_result(
        result: CallToolResult,
    ) -> dict[str, Any]:
        """Convert an MCP result into a structured envelope."""

        content = [
            item.model_dump(
                mode="json",
                exclude_none=True,
            )
            for item in result.content
        ]

        return {
            "success": not result.isError,
            "data": result.structuredContent,
            "content": content,
        }
