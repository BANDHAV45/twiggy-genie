import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.main import app
from backend.app.database.connection import Base, get_db
from backend.app.models.user import User


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    User.__table__.create(engine)

    TestSession = sessionmaker(
        bind=engine,
        expire_on_commit=False,
    )

    def override_get_db():
        with TestSession() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def profile():
    return {
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": ["peanut"],
        "budget": 500,
    }


@pytest.fixture
def registration(profile):
    return {
        **profile,
        "name": "Test User",
        "email": "test@example.com",
        "password": "TestPassword123!",
        "address": "Bengaluru Test Address",
    }


def create_token(client, profile):
    response = client.post(
        "/api/eval/token",
        json=profile,
    )
    assert response.status_code == 200
    return response.json()["token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200


def test_eval_token(client, profile):
    token = create_token(client, profile)
    assert isinstance(token, str)
    assert token


def test_authenticated_profile(client, profile):
    token = create_token(client, profile)

    response = client.get(
        "/api/auth/me",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    data = response.json()

    assert data["city"] == "Bengaluru"
    assert data["diet"] == "veg"
    assert data["allergens"] == ["peanut"]
    assert float(data["budget"]) == 500
    assert "password_hash" not in data


def test_missing_token(client):
    response = client.get("/api/auth/me")
    assert response.status_code == 401


def test_invalid_token(client):
    response = client.get(
        "/api/auth/me",
        headers=auth_headers("invalid-token"),
    )
    assert response.status_code == 401


def test_eval_user_isolation(client, profile):
    first_token = create_token(client, profile)

    second_profile = {
        **profile,
        "diet": "jain",
        "allergens": ["dairy"],
    }

    second_token = create_token(
        client,
        second_profile,
    )

    first = client.get(
        "/api/auth/me",
        headers=auth_headers(first_token),
    )

    second = client.get(
        "/api/auth/me",
        headers=auth_headers(second_token),
    )

    assert first.status_code == 200
    assert second.status_code == 200

    first_user = first.json()
    second_user = second.json()

    assert first_user["id"] != second_user["id"]
    assert first_user["diet"] == "veg"
    assert second_user["diet"] == "jain"
    assert first_user["allergens"] == ["peanut"]
    assert second_user["allergens"] == ["dairy"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("city", "Unknown City"),
        ("diet", "invalid"),
        ("allergens", ["unknown"]),
        ("budget", -100),
        ("budget", 0),
    ],
)
def test_invalid_eval_profile(
    client,
    profile,
    field,
    value,
):
    profile[field] = value

    response = client.post(
        "/api/eval/token",
        json=profile,
    )

    assert response.status_code == 422


def test_registration(client, registration):
    response = client.post(
        "/api/auth/register",
        json=registration,
    )

    assert response.status_code == 201
    assert "password_hash" not in response.json()
    assert "password" not in response.json()


def test_duplicate_registration(client, registration):
    first = client.post(
        "/api/auth/register",
        json=registration,
    )

    second = client.post(
        "/api/auth/register",
        json=registration,
    )

    assert first.status_code == 201
    assert second.status_code == 409


def test_successful_login(client, registration):
    registered = client.post(
        "/api/auth/register",
        json=registration,
    )

    assert registered.status_code == 201

    response = client.post(
        "/api/auth/login",
        json={
            "email": registration["email"],
            "password": registration["password"],
        },
    )

    assert response.status_code == 200

    token = response.json()["token"]

    profile_response = client.get(
        "/api/auth/me",
        headers=auth_headers(token),
    )

    assert profile_response.status_code == 200
    assert profile_response.json()["id"] == registered.json()["id"]


def test_wrong_password(client, registration):
    client.post(
        "/api/auth/register",
        json=registration,
    )

    response = client.post(
        "/api/auth/login",
        json={
            "email": registration["email"],
            "password": "wrong-password",
        },
    )

    assert response.status_code == 401


def test_unknown_account(client):
    response = client.post(
        "/api/auth/login",
        json={
            "email": "unknown@example.com",
            "password": "TestPassword123!",
        },
    )

    assert response.status_code == 401


def test_eval_account_cannot_login(client, profile):
    token = create_token(client, profile)

    user = client.get(
        "/api/auth/me",
        headers=auth_headers(token),
    ).json()

    response = client.post(
        "/api/auth/login",
        json={
            "email": user["email"],
            "password": "TestPassword123!",
        },
    )

    assert response.status_code == 401
