from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from jwt.exceptions import InvalidTokenError

from backend.app.core.config import settings

password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    if not isinstance(password, str):
        raise TypeError("Password must be a string")

    if not password.strip():
        raise ValueError("Password cannot be empty")

    return password_hasher.hash(password)


def verify_password(
    password: str,
    password_hash: str | None,
) -> bool:
    if not password_hash:
        return False

    if not isinstance(password, str):
        return False

    try:
        return password_hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def create_access_token(user_id: str) -> str:
    if not isinstance(user_id, str):
        raise TypeError("User ID must be a string")

    if not user_id.strip():
        raise ValueError("User ID cannot be empty")

    now = datetime.now(timezone.utc)

    expires_at = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    payload = {
        "sub": user_id,
        "iat": now,
        "exp": expires_at,
        "jti": str(uuid4()),
        "type": "access",
    }

    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> str:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY.get_secret_value(),
            algorithms=[settings.JWT_ALGORITHM],
            options={
                "require": ["sub", "iat", "exp", "jti", "type"],
            },
        )
    except InvalidTokenError as exc:
        raise ValueError("Invalid or expired access token") from exc

    if payload.get("type") != "access":
        raise ValueError("Invalid token type")

    user_id = payload.get("sub")

    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("Invalid token subject")

    return user_id
