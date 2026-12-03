"""Expose the lesson catalog, group intake, and itinerary decisions."""

from fastapi import APIRouter

from domain import catalog_routes, group_routes, itinerary_routes, replan_routes

router = APIRouter()
for feature in (catalog_routes.router, group_routes.router, itinerary_routes.router,
                replan_routes.router):
    router.include_router(feature)
