from fastapi import APIRouter, HTTPException, status

from backend.app.auth.dependencies import (
    CurrentUser,
    DatabaseSession,
)
from backend.app.schemas.auth import (
    EvalTokenRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from backend.app.services.auth_service import (
    AuthenticationError,
    DuplicateEmailError,
    authenticate_user,
    create_eval_user,
    register_user,
)

router = APIRouter(
    prefix="/api",
    tags=["Authentication"],
)


@router.post(
    "/auth/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    request: RegisterRequest,
    db: DatabaseSession,
):
    try:
        return register_user(db, request)

    except DuplicateEmailError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/auth/login",
    response_model=TokenResponse,
)
def login(
    request: LoginRequest,
    db: DatabaseSession,
):
    try:
        token = authenticate_user(db, request)

    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return TokenResponse(token=token)


@router.post(
    "/eval/token",
    response_model=TokenResponse,
)
def evaluation_token(
    request: EvalTokenRequest,
    db: DatabaseSession,
):
    token = create_eval_user(db, request)

    return TokenResponse(token=token)


@router.get(
    "/auth/me",
    response_model=UserResponse,
)
def get_profile(current_user: CurrentUser):
    return current_user
