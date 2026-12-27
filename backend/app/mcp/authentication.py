from contextlib import contextmanager
from contextvars import ContextVar

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.database.connection import SessionLocal
from backend.app.models.user import User
from backend.app.services.auth_service import (
    AuthenticationError,
    get_authenticated_user,
)

authenticated_user_id: ContextVar[str | None] = ContextVar(
    "authenticated_mcp_user_id",
    default=None,
)


class MCPAuthenticationError(Exception):
    pass


def get_mcp_user_id() -> str:
    user_id = authenticated_user_id.get()

    if user_id is None:
        raise MCPAuthenticationError("Authentication required")

    return user_id


@contextmanager
def authenticated_session():
    user_id = get_mcp_user_id()

    with SessionLocal() as db:
        user = db.get(User, user_id)

        if user is None or not user.is_active:
            raise MCPAuthenticationError("Invalid or inactive user")

        try:
            yield db, user

        except Exception:
            db.rollback()
            raise


class MCPAuthenticationMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))

        authorization = headers.get(
            b"authorization",
            b"",
        ).decode("latin-1")

        scheme, _, token = authorization.partition(" ")

        if scheme.lower() != "bearer" or not token.strip():
            await self.reject(scope, receive, send)
            return

        try:
            with SessionLocal() as db:
                user = get_authenticated_user(
                    db,
                    token.strip(),
                )

                if user is None or not user.is_active:
                    raise ValueError("Invalid user")

                user_id = user.id

        except (AuthenticationError, ValueError):
            await self.reject(scope, receive, send)
            return

        context_token = authenticated_user_id.set(user_id)

        try:
            await self.app(scope, receive, send)

        finally:
            authenticated_user_id.reset(context_token)

    @staticmethod
    async def reject(
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        response = JSONResponse(
            status_code=401,
            content={
                "error": "unauthorized",
                "message": ("A valid bearer token is required"),
            },
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

        await response(scope, receive, send)
