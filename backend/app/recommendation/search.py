from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.guardrails.food_policy import evaluate_food_policy
from backend.app.models.catalogue import Dish, Restaurant
from backend.app.models.user import User
from backend.app.recommendation.availability import (
    IST,
    is_restaurant_open,
)
from backend.app.recommendation.delivery import (
    estimate_delivery_minutes,
)
from backend.app.schemas.catalogue import (
    DishRecommendation,
    SearchRequest,
    SearchResponse,
)


def build_search_query(
    user: User,
    request: SearchRequest,
    budget: Decimal,
):
    statement = (
        select(Dish, Restaurant)
        .join(
            Restaurant,
            Dish.restaurant_id == Restaurant.id,
        )
        .where(
            Restaurant.city == user.city,
            Restaurant.is_open.is_(True),
            Dish.price <= budget,
            Dish.rating >= request.min_rating,
            Dish.spice_level >= request.min_spice,
            Dish.spice_level <= request.max_spice,
        )
    )

    if request.cuisine:
        statement = statement.where(Restaurant.cuisine.ilike(request.cuisine.strip()))

    if request.restaurant_id:
        statement = statement.where(Restaurant.id == request.restaurant_id)

    if request.restaurant_name:
        statement = statement.where(
            Restaurant.name.ilike(request.restaurant_name.strip())
        )

    if request.query and request.query.strip():
        for word in request.query.strip().split():
            statement = statement.where(
                Dish.name.icontains(
                    word,
                    autoescape=True,
                )
            )

    return statement


def calculate_match_score(
    dish: Dish,
    restaurant: Restaurant,
    eta_minutes: int,
    budget: Decimal,
) -> float:
    dish_quality = dish.rating / 5
    restaurant_quality = restaurant.rating / 5

    affordability = max(
        0.0,
        1.0 - float(dish.price / budget),
    )

    delivery_score = 1 / (1 + eta_minutes / 30)

    score = (
        0.40 * dish_quality
        + 0.25 * restaurant_quality
        + 0.20 * affordability
        + 0.15 * delivery_score
    )

    return round(score * 100, 2)


def evaluate_candidate(
    user: User,
    dish: Dish,
    restaurant: Restaurant,
    request: SearchRequest,
    budget: Decimal,
    now: datetime,
) -> DishRecommendation | None:
    if not is_restaurant_open(restaurant, now):
        return None

    decision = evaluate_food_policy(
        user,
        dish,
        request.additional_allergens,
    )

    if not decision.allowed:
        return None

    eta = estimate_delivery_minutes(
        user.city,
        restaurant.lat,
        restaurant.lng,
        dish.prep_minutes,
    )

    if request.max_eta_minutes is not None and eta > request.max_eta_minutes:
        return None

    score = calculate_match_score(
        dish,
        restaurant,
        eta,
        budget,
    )

    return DishRecommendation(
        dish_id=dish.id,
        dish_name=dish.name,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        price=dish.price,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        allergens=list(dish.allergens),
        spice_level=dish.spice_level,
        dish_rating=dish.rating,
        restaurant_rating=restaurant.rating,
        eta_minutes=eta,
        match_score=score,
    )


def search_dishes(
    db: Session,
    user: User,
    request: SearchRequest,
    now: datetime | None = None,
) -> SearchResponse:
    if request.min_spice > request.max_spice:
        raise ValueError("Invalid spice range")

    if now is None:
        now = datetime.now(IST)

    budget = request.max_price if request.max_price is not None else user.budget

    statement = build_search_query(
        user,
        request,
        budget,
    )

    candidates = db.execute(statement).all()

    results: list[DishRecommendation] = []

    for dish, restaurant in candidates:
        recommendation = evaluate_candidate(
            user,
            dish,
            restaurant,
            request,
            budget,
            now,
        )

        if recommendation is not None:
            results.append(recommendation)

    results.sort(
        key=lambda item: (
            -item.match_score,
            item.eta_minutes,
            item.price,
            item.dish_id,
        )
    )

    total_matches = len(results)

    message = (
        f"Found {total_matches} matching dishes"
        if total_matches
        else "No dishes satisfy all requested constraints"
    )

    return SearchResponse(
        total_matches=total_matches,
        results=results[: request.limit],
        message=message,
    )
