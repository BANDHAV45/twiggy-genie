import asyncio
from collections.abc import AsyncIterator

from google import genai
from google.genai import errors, types

from backend.app.core.config import settings


class LLMClientError(Exception):
    """Raised when an LLM operation fails."""


class GeminiLLMClient:
    """Asynchronous Gemini client for the Twiggy Genie agent."""

    def __init__(self) -> None:
        api_key = settings.GEMINI_API_KEY

        if api_key is None or not api_key.get_secret_value().strip():
            raise LLMClientError("Gemini API key is not configured.")

        self.model = settings.GEMINI_MODEL

        self._client = genai.Client(
            api_key=api_key.get_secret_value(),
        )

    def build_config(
        self,
        system_instruction: str | None = None,
        tools: list[types.Tool] | None = None,
    ) -> types.GenerateContentConfig:
        """Build the configuration for a generation request."""

        return types.GenerateContentConfig(
            temperature=settings.GEMINI_TEMPERATURE,
            max_output_tokens=settings.GEMINI_MAX_OUTPUT_TOKENS,
            system_instruction=system_instruction,
            tools=tools,
            automatic_function_calling=(
                types.AutomaticFunctionCallingConfig(
                    disable=True,
                )
            ),
        )

    async def generate(
        self,
        contents: str | list[types.Content],
        system_instruction: str | None = None,
        tools: list[types.Tool] | None = None,
    ) -> types.GenerateContentResponse:
        """Generate a response asynchronously."""

        config = self.build_config(
            system_instruction=system_instruction,
            tools=tools,
        )

        try:
            return await asyncio.wait_for(
                self._client.aio.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                ),
                timeout=settings.AGENT_TIMEOUT_SECONDS,
            )

        except asyncio.TimeoutError as exc:
            raise LLMClientError("Gemini generation timed out.") from exc

        except errors.APIError as exc:
            raise LLMClientError(
                f"Gemini API request failed (status: {exc.code})."
            ) from exc

    async def stream(
        self,
        contents: str | list[types.Content],
        system_instruction: str | None = None,
        tools: list[types.Tool] | None = None,
    ) -> AsyncIterator[types.GenerateContentResponse]:
        """Stream raw Gemini response chunks asynchronously."""

        config = self.build_config(
            system_instruction=system_instruction,
            tools=tools,
        )

        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + settings.AGENT_TIMEOUT_SECONDS

            response = await asyncio.wait_for(
                self._client.aio.models.generate_content_stream(
                    model=self.model,
                    contents=contents,
                    config=config,
                ),
                timeout=settings.AGENT_TIMEOUT_SECONDS,
            )

            iterator = response.__aiter__()

            try:
                while True:
                    remaining = deadline - loop.time()

                    if remaining <= 0:
                        raise asyncio.TimeoutError

                    try:
                        chunk = await asyncio.wait_for(
                            iterator.__anext__(),
                            timeout=remaining,
                        )
                    except StopAsyncIteration:
                        break

                    yield chunk

            finally:
                await response.aclose()

        except asyncio.TimeoutError as exc:
            raise LLMClientError("Gemini streaming timed out.") from exc

        except errors.APIError as exc:
            raise LLMClientError(
                f"Gemini streaming failed (status: {exc.code})."
            ) from exc

    @staticmethod
    def get_token_usage(
        response: types.GenerateContentResponse,
    ) -> dict[str, int]:
        """Extract token usage for monitoring and evaluation."""

        usage = response.usage_metadata

        if usage is None:
            return {
                "input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "total_tokens": 0,
            }

        return {
            "input_tokens": usage.prompt_token_count or 0,
            "output_tokens": usage.candidates_token_count or 0,
            "thinking_tokens": usage.thoughts_token_count or 0,
            "total_tokens": usage.total_token_count or 0,
        }

    async def close(self) -> None:
        """Release resources owned by the Gemini client."""

        try:
            await self._client.aio.aclose()
        finally:
            self._client.close()
