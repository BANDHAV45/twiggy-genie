from math import asin, ceil, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0
AVERAGE_DELIVERY_SPEED_KMH = 25.0

CITY_COORDINATES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}


def haversine_distance(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
) -> float:
    if not (-90 <= lat1 <= 90 and -90 <= lat2 <= 90):
        raise ValueError("Invalid latitude")

    if not (-180 <= lng1 <= 180 and -180 <= lng2 <= 180):
        raise ValueError("Invalid longitude")

    lat1, lng1, lat2, lng2 = map(
        radians,
        (lat1, lng1, lat2, lng2),
    )

    delta_lat = lat2 - lat1
    delta_lng = lng2 - lng1

    a = sin(delta_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(delta_lng / 2) ** 2

    a = min(1.0, max(0.0, a))

    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def estimate_delivery_minutes(
    city: str,
    restaurant_lat: float,
    restaurant_lng: float,
    prep_minutes: int,
) -> int:
    if city not in CITY_COORDINATES:
        raise ValueError("Unsupported delivery city")

    if type(prep_minutes) is not int or prep_minutes <= 0:
        raise ValueError("Invalid preparation time")

    user_lat, user_lng = CITY_COORDINATES[city]

    distance = haversine_distance(
        user_lat,
        user_lng,
        restaurant_lat,
        restaurant_lng,
    )

    travel_minutes = ceil(distance / AVERAGE_DELIVERY_SPEED_KMH * 60)

    return prep_minutes + travel_minutes
