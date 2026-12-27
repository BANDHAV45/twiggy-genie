from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from backend.app.auth.dependencies import CurrentUser, DatabaseSession
from backend.app.models.catalogue import Restaurant
from backend.app.recommendation.availability import is_restaurant_open
from backend.app.recommendation.search import search_dishes
from backend.app.schemas.catalogue import SearchRequest, SearchResponse

router = APIRouter(
    prefix="/api/catalogue",
    tags=["Catalogue"],
)


@router.post(
    "/search",
    response_model=SearchResponse,
    responses={422: {"description": "Invalid search parameters"}},
)
def search_catalogue(
    request: SearchRequest,
    db: DatabaseSession,
    user: CurrentUser,
):
    try:
        return search_dishes(db, user, request)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.get("/restaurants")
def list_restaurants(
    db: DatabaseSession,
    user: CurrentUser,
    cuisine: str | None = None,
):
    statement = select(Restaurant).where(
        Restaurant.city == user.city,
        Restaurant.is_open.is_(True),
    )

    if cuisine:
        statement = statement.where(Restaurant.cuisine.ilike(cuisine.strip()))

    restaurants = db.scalars(statement).all()

    results = [
        {
            "restaurant_id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "rating": restaurant.rating,
            "price_band": restaurant.price_band,
            "open_hours": restaurant.open_hours,
            "is_open": True,
        }
        for restaurant in restaurants
        if is_restaurant_open(restaurant)
    ]

    results.sort(
        key=lambda item: (
            -item["rating"],
            item["restaurant_id"],
        )
    )

    return {
        "total_matches": len(results),
        "restaurants": results,
    }


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=SearchResponse,
    responses={
        404: {"description": "Restaurant not found in your city"},
        409: {"description": "Restaurant is currently closed"},
    },
)
def get_restaurant_menu(
    restaurant_id: str,
    db: DatabaseSession,
    user: CurrentUser,
):
    restaurant = db.get(Restaurant, restaurant_id)

    if restaurant is None or restaurant.city != user.city:
        raise HTTPException(
            status_code=404,
            detail="Restaurant not found in your city",
        )

    if not is_restaurant_open(restaurant):
        raise HTTPException(
            status_code=409,
            detail="Restaurant is currently closed",
        )

    request = SearchRequest(
        restaurant_id=restaurant_id,
        limit=50,
    )

    return search_dishes(db, user, request)
