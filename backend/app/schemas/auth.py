from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)

DietType = Literal[
    "veg",
    "jain",
    "eggetarian",
    "nonveg",
]

AllergenType = Literal[
    "peanut",
    "tree_nut",
    "dairy",
    "gluten",
    "egg",
    "soy",
    "shellfish",
]

CityType = Literal[
    "Bengaluru",
    "Mumbai",
    "Delhi",
    "Hyderabad",
    "Chennai",
    "Pune",
]


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: CityType
    diet: DietType

    allergens: list[AllergenType] = Field(
        default_factory=list,
        max_length=7,
    )

    budget: Decimal = Field(
        default=Decimal("500.00"),
        gt=0,
        max_digits=10,
        decimal_places=2,
    )

    @field_validator("city", mode="before")
    @classmethod
    def normalize_city(cls, value):
        if isinstance(value, str):
            return value.strip().title()
        return value

    @field_validator("allergens")
    @classmethod
    def remove_duplicate_allergens(cls, value):
        return list(dict.fromkeys(value))


class RegisterRequest(ProfileInput):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    address: str = Field(min_length=1, max_length=500)

    @field_validator("name", "address", mode="before")
    @classmethod
    def clean_text(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        if not value.strip():
            raise ValueError("Password cannot be blank")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class EvalTokenRequest(ProfileInput):
    pass


class TokenResponse(BaseModel):
    token: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: EmailStr
    city: CityType
    address: str | None
    diet: DietType
    allergens: list[AllergenType]
    budget: Decimal
