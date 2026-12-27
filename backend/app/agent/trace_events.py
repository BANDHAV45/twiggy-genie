"""Request-local observability. No model or checkout authority lives here."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from backend.app.agent.contracts import ToolTrace

_listener: ContextVar[Callable[[ToolTrace], None] | None] = ContextVar(
    "genie_trace_listener", default=None
)


@contextmanager
def listen_for_tools(listener: Callable[[ToolTrace], None]) -> Iterator[None]:
    token = _listener.set(listener)
    try:
        yield
    finally:
        _listener.reset(token)


def emit_tool_trace(trace: ToolTrace) -> None:
    listener = _listener.get()
    if listener is not None:
        listener(trace)
