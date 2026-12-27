from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.auth.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from backend.app.models.user import User
from backend.app.schemas.auth import (
    EvalTokenRequest,
    LoginRequest,
    RegisterRequest,
)

INVALID_CREDENTIALS = "Invalid credentials"


class DuplicateEmailError(Exception):
    pass


class AuthenticationError(Exception):
    pass


def get_user_by_email(
    db: Session,
    email: str,
) -> User | None:
    normalized_email = email.strip().lower()

    statement = select(User).where(User.email == normalized_email)

    return db.scalar(statement)


def get_user_by_id(
    db: Session,
    user_id: str,
) -> User | None:
    return db.get(User, user_id)


def register_user(
    db: Session,
    request: RegisterRequest,
) -> User:
    email = str(request.email).strip().lower()

    if get_user_by_email(db, email):
        raise DuplicateEmailError("Email already registered")

    user = User(
        name=request.name,
        email=email,
        password_hash=hash_password(request.password),
        city=request.city,
        address=request.address,
        diet=request.diet,
        allergens=list(request.allergens),
        budget=request.budget,
        is_active=True,
        is_eval_user=False,
    )

    try:
        db.add(user)
        db.commit()

    except IntegrityError as exc:
        db.rollback()

        if get_user_by_email(db, email):
            raise DuplicateEmailError("Email already registered") from exc

        raise

    db.refresh(user)

    return user


def authenticate_user(
    db: Session,
    request: LoginRequest,
) -> str:
    user = get_user_by_email(
        db,
        str(request.email),
    )

    if user is None:
        raise AuthenticationError(INVALID_CREDENTIALS)

    if not user.is_active or user.is_eval_user:
        raise AuthenticationError(INVALID_CREDENTIALS)

    if not verify_password(
        request.password,
        user.password_hash,
    ):
        raise AuthenticationError(INVALID_CREDENTIALS)

    return create_access_token(user.id)


def create_eval_user(
    db: Session,
    request: EvalTokenRequest,
) -> str:
    unique_id = uuid4().hex

    user = User(
        name=f"Evaluation User {unique_id[:8]}",
        email=f"eval-{unique_id}@example.com",
        password_hash=None,
        city=request.city,
        address=None,
        diet=request.diet,
        allergens=list(request.allergens),
        budget=request.budget,
        is_active=True,
        is_eval_user=True,
    )

    try:
        db.add(user)
        db.flush()

        token = create_access_token(user.id)

        db.commit()

    except Exception:
        db.rollback()
        raise

    return token


def get_authenticated_user(
    db: Session,
    token: str,
) -> User:
    try:
        user_id = decode_access_token(token)

    except ValueError as exc:
        raise AuthenticationError("Invalid or expired token") from exc

    user = get_user_by_id(db, user_id)

    if user is None or not user.is_active:
        raise AuthenticationError("Invalid or inactive account")

    return user
