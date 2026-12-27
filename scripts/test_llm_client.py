import asyncio
from time import perf_counter

from backend.app.agent.llm_client import GeminiLLMClient


async def main() -> None:
    client = GeminiLLMClient()

    print("=" * 60)
    print("TWIGGY GENIE - LLM CLIENT SMOKE TEST")
    print("=" * 60)
    print(f"Model: {client.model}")

    try:
        # Test 1: Asynchronous generation
        print("\nTEST 1: Asynchronous generation")

        start = perf_counter()

        response = await client.generate(contents="Reply with exactly: Genie is ready")

        elapsed = perf_counter() - start

        assert response.text
        assert "Genie is ready" in response.text

        print(f"Response: {response.text}")
        print(f"Latency: {elapsed:.2f} seconds")
        print("[PASS] Asynchronous generation")

        # Test 2: Token usage
        print("\nTEST 2: Token usage")

        usage = client.get_token_usage(response)

        assert usage["input_tokens"] > 0
        assert usage["output_tokens"] > 0
        assert usage["total_tokens"] > 0

        for name, value in usage.items():
            print(f"{name}: {value}")

        print("[PASS] Token usage extraction")

        # Test 3: System instructions
        print("\nTEST 3: System instructions")

        response = await client.generate(
            contents="What is your name?",
            system_instruction=(
                "Your name is Twiggy Genie. Reply with only your name."
            ),
        )

        assert response.text
        assert "Twiggy Genie" in response.text

        print(f"Response: {response.text}")
        print("[PASS] System instructions")

        # Test 4: Streaming
        print("\nTEST 4: Streaming generation")

        chunks: list[str] = []
        chunk_count = 0
        first_token_latency = None
        start = perf_counter()

        async for chunk in client.stream(
            contents=("Describe masala dosa in three short sentences.")
        ):
            if chunk.text:
                if first_token_latency is None:
                    first_token_latency = perf_counter() - start

                chunks.append(chunk.text)
                chunk_count += 1
                print(chunk.text, end="", flush=True)

        elapsed = perf_counter() - start
        full_response = "".join(chunks)

        assert full_response.strip()
        assert chunk_count > 0
        assert first_token_latency is not None

        print(f"\nText chunks: {chunk_count}")
        print(f"First text latency: {first_token_latency:.2f}s")
        print(f"Total streaming latency: {elapsed:.2f}s")
        print("[PASS] Streaming generation")

    finally:
        await client.close()

    print("\n[PASS] Client resource cleanup")

    print("\n" + "=" * 60)
    print("LLM CLIENT SMOKE TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
