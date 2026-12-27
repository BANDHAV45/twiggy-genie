
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest

from backend.app.auth.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from backend.app.core.config import settings


@pytest.fixture(scope="module")
def password_hash():
    return hash_password("TestPassword123!")


def test_password_hash_is_not_plaintext(password_hash):
    assert password_hash != "TestPassword123!"


def test_argon2id_hash(password_hash):
    assert password_hash.startswith("$argon2id$")


def test_correct_password(password_hash):
    assert verify_password("TestPassword123!", password_hash)


def test_wrong_password(password_hash):
    assert not verify_password("wrong-password", password_hash)


def test_unique_password_hashes(password_hash):
    second_hash = hash_password("TestPassword123!")
    assert password_hash != second_hash


@pytest.mark.parametrize("password", ["", " ", "   "])
def test_empty_password(password):
    with pytest.raises(ValueError):
        hash_password(password)


def test_invalid_password_type():
    with pytest.raises(TypeError):
        hash_password(123)


def test_missing_password_hash():
    assert not verify_password("password", None)


def test_invalid_password_hash():
    assert not verify_password("password", "invalid-hash")


def test_invalid_verification_password_type(password_hash):
    assert not verify_password(123, password_hash)


def test_access_token_generation():
    token = create_access_token("user-001")
    assert isinstance(token, str)
    assert token


def test_access_token_decoding():
    token = create_access_token("user-001")
    assert decode_access_token(token) == "user-001"


def test_unique_access_tokens():
    first = create_access_token("user-001")
    second = create_access_token("user-001")
    assert first != second


def test_empty_user_id():
    with pytest.raises(ValueError):
        create_access_token("")


def test_invalid_user_id_type():
    with pytest.raises(TypeError):
        create_access_token(123)


def test_invalid_token():
    with pytest.raises(ValueError):
        decode_access_token("invalid-token")


def test_tampered_token():
    token = create_access_token("user-001")
    header, payload, signature = token.split(".")

    replacement = "A" if signature[0] != "A" else "B"
    tampered_signature = replacement + signature[1:]

    tampered_token = (
        f"{header}.{payload}.{tampered_signature}"
    )

    with pytest.raises(ValueError):
        decode_access_token(tampered_token)


def build_test_token(
    expires_at,
    token_type="access",
    secret=None,
):
    now = datetime.now(timezone.utc)

    payload = {
        "sub": "user-001",
        "iat": now - timedelta(minutes=10),
        "exp": expires_at,
        "jti": str(uuid4()),
        "type": token_type,
    }

    return jwt.encode(
        payload,
        secret or settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )


def test_expired_token():
    token = build_test_token(
        datetime.now(timezone.utc) - timedelta(minutes=1)
    )

    with pytest.raises(ValueError):
        decode_access_token(token)


def test_wrong_token_type():
    token = build_test_token(
        datetime.now(timezone.utc) + timedelta(minutes=5),
        token_type="refresh",
    )

    with pytest.raises(ValueError, match="Invalid token type"):
        decode_access_token(token)


def test_forged_token_signature():
    token = build_test_token(
        datetime.now(timezone.utc) + timedelta(minutes=5),
        secret="incorrect-signing-key-for-testing-123456",
    )

    with pytest.raises(ValueError):
        decode_access_token(token)


def test_missing_required_claims():
    token = jwt.encode(
        {"sub": "user-001"},
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(ValueError):
        decode_access_token(token)
