import asyncio
from time import perf_counter

from backend.app.agent.contracts import AgentRequest
from backend.app.agent.conversation_manager import (
    ConversationManager,
)
from backend.app.agent.orchestrator import (
    READ_ONLY_TOOLS,
    AgentOrchestrator,
)
from scripts.test_agent_orchestrator import create_customer


def inspect_function_batches(messages):
    """Inspect native model calls and grouped responses."""

    batch_sizes = []

    for index, content in enumerate(messages):
        if content.role != "model":
            continue

        calls = [
            part.function_call
            for part in content.parts or []
            if part.function_call is not None
        ]

        if not calls:
            continue

        batch_sizes.append(len(calls))

        assert index + 1 < len(messages), "Missing function response content"

        response_content = messages[index + 1]

        assert response_content.role == "user"

        responses = [
            part.function_response
            for part in response_content.parts or []
            if part.function_response is not None
        ]

        assert len(responses) == len(calls), "Function response count mismatch"

        for call, response in zip(calls, responses):
            assert call.name == response.name

            if call.id is not None:
                assert call.id == response.id

        assert len(calls) <= 5

        print(
            "Native batch:",
            [call.name for call in calls],
        )

    return batch_sizes


async def run_test_case(
    agent,
    customer,
    manager,
    label,
    message,
    expected_tools,
    minimum_calls=2,
    conversation_id=None,
):
    """Execute and validate a compound customer request."""

    print("\n" + "=" * 60)
    print(label)
    print("=" * 60)

    print("Customer:", message)

    previous_count = 0

    if conversation_id is not None:
        existing = manager.get_conversation(
            customer.user_id,
            conversation_id,
        )

        previous_count = existing.message_count

    response = await agent.run(
        AgentRequest(
            message=message,
            conversation_id=conversation_id,
        ),
        customer,
    )

    print("Status:", response.status)
    print("Genie:", response.message)

    if response.error_code:
        print("Error code:", response.error_code)

    assert response.status == "completed", (
        response.error_code,
        response.message,
    )

    assert response.message.strip()

    if conversation_id is not None:
        assert response.conversation_id == conversation_id

    successful_tools = []

    print("\nTool traces:")

    for trace in response.tool_traces:
        print(
            f"  {trace.tool_name} | "
            f"success={trace.success} | "
            f"executed={trace.executed} | "
            f"latency={trace.latency_ms:.2f}ms"
        )

        if trace.executed:
            assert trace.tool_name in READ_ONLY_TOOLS

        assert not trace.outcome_unknown

        if trace.success and trace.executed:
            successful_tools.append(trace.tool_name)

    for expected_tool in set(expected_tools):
        assert successful_tools.count(expected_tool) >= expected_tools.count(
            expected_tool
        ), f"Missing successful tool: {expected_tool}"

    assert len(successful_tools) >= minimum_calls

    metrics = response.metrics

    assert metrics.tool_calls <= 20

    assert metrics.tool_calls == len(response.tool_traces)

    assert (
        metrics.successful_tool_calls + metrics.failed_tool_calls == metrics.tool_calls
    )

    assert metrics.llm_calls >= 2
    assert metrics.total_tokens > 0

    conversation = manager.get_conversation(
        customer.user_id,
        response.conversation_id,
    )

    new_messages = conversation.get_history()[previous_count:]

    batch_sizes = inspect_function_batches(new_messages)

    assert batch_sizes

    assert sum(batch_sizes) == metrics.tool_calls

    maximum_batch_size = max(batch_sizes)

    print("\nBatch sizes:", batch_sizes)
    print("Maximum batch size:", maximum_batch_size)

    if maximum_batch_size > 1:
        print("[PASS] Multiple calls executed in one reasoning iteration")
    else:
        print("[INFO] Model chose separate reasoning iterations")

    print(
        "Metrics:",
        metrics.model_dump_json(indent=2),
    )

    print(
        "Effective allergens:",
        response.effective_allergens,
    )

    print("[PASS] Compound request completed")

    return response, maximum_batch_size


async def main():
    started_at = perf_counter()

    print("=" * 60)
    print("TWIGGY GENIE - COMPOUND REQUEST TEST")
    print("=" * 60)

    customer = await create_customer()

    manager = ConversationManager()

    agent = AgentOrchestrator(manager)

    print("[PASS] Customer authenticated")
    print("[PASS] Orchestrator initialized")

    results = []

    # TEST 1: Two independent tools.

    first, first_batch = await run_test_case(
        agent=agent,
        customer=customer,
        manager=manager,
        label="TEST 1 - SEARCH AND CART",
        message=(
            "Find spicy vegetarian food under "
            "300 rupees, avoiding peanuts, "
            "and also show my current cart. "
            "Complete both tasks."
        ),
        expected_tools=[
            "search_restaurants",
            "view_cart",
        ],
    )

    results.append((first, first_batch))

    # TEST 2: Two independent searches.

    second, second_batch = await run_test_case(
        agent=agent,
        customer=customer,
        manager=manager,
        label="TEST 2 - MULTIPLE CUISINE SEARCHES",
        message=(
            "Search separately for South Indian "
            "vegetarian dishes under 300 rupees "
            "and North Indian vegetarian dishes "
            "under 300 rupees. Avoid peanuts. "
            "Perform a separate search for each cuisine."
        ),
        expected_tools=[
            "search_restaurants",
            "search_restaurants",
        ],
    )

    results.append((second, second_batch))

    # TEST 3: Session restriction retention.
    # Explicitly record soy until automatic
    # restriction extraction is implemented.

    conversation = manager.get_conversation(
        customer.user_id,
        first.conversation_id,
    )

    agent.restriction_manager.remember_allergens(
        conversation,
        ["soy"],
    )

    third, third_batch = await run_test_case(
        agent=agent,
        customer=customer,
        manager=manager,
        label="TEST 3 - RESTRICTIONS AND CART",
        message=(
            "Also avoid soy. Find vegetarian "
            "food under 250 rupees and "
            "show my current cart."
        ),
        expected_tools=[
            "search_restaurants",
            "view_cart",
        ],
        conversation_id=first.conversation_id,
    )

    results.append((third, third_batch))

    assert third.effective_allergens == [
        "peanut",
        "soy",
    ]

    print("[PASS] Session restrictions preserved")

    assert manager.conversation_count == 2

    total_tool_calls = sum(response.metrics.tool_calls for response, _ in results)

    total_llm_calls = sum(response.metrics.llm_calls for response, _ in results)

    total_tokens = sum(response.metrics.total_tokens for response, _ in results)

    average_latency = sum(response.metrics.latency_ms for response, _ in results) / len(
        results
    )

    maximum_batch_size = max(batch_size for _, batch_size in results)

    multi_call_cases = sum(batch_size > 1 for _, batch_size in results)

    print("\n" + "=" * 60)
    print("FINAL COMPOUND REQUEST SUMMARY")
    print("=" * 60)

    print("Completed test cases:", len(results))
    print("Total tool calls:", total_tool_calls)
    print("Total LLM calls:", total_llm_calls)
    print("Total tokens:", total_tokens)

    print(
        "Maximum batch size:",
        maximum_batch_size,
    )

    print(
        "Cases using multi-call batches:",
        multi_call_cases,
    )

    print(
        "Average turn latency:",
        round(average_latency / 1000, 2),
        "seconds",
    )

    print(
        "Total execution time:",
        round(perf_counter() - started_at, 2),
        "seconds",
    )

    print("\n[PASS] Compound requests completed")
    print("[PASS] Function responses matched")
    print("[PASS] Tool execution limits respected")
    print("[PASS] Read-only restrictions respected")
    print("[PASS] Session restrictions retained")

    if maximum_batch_size > 1:
        print("[PASS] Real multi-call batch verified")

        print("\nLIVE COMPOUND REQUEST TEST PASSED")
    else:
        print(
            "\n[INCONCLUSIVE] Compound requests "
            "passed, but Gemini did not generate "
            "a multi-call batch."
        )


if __name__ == "__main__":
    asyncio.run(main())
