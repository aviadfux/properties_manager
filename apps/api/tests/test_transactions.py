"""Every request's transaction is committed before the response is sent (see app/auth/deps.py get_db)."""

from fastapi.routing import APIRoute

from app.auth.deps import get_db
from app.main import app


def _db_dependencies(dependant):
    for sub in dependant.dependencies:
        if sub.call is get_db:
            yield sub
        yield from _db_dependencies(sub)


def _api_routes(routes):
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):  # a router added with include_router
            yield from _api_routes(route.original_router.routes)


def test_every_route_commits_before_answering():
    routes = list(_api_routes(app.routes))
    found = [(route.path, sub.scope) for route in routes for sub in _db_dependencies(route.dependant)]
    assert found, "no route uses get_db"
    assert {scope for _, scope in found} == {"function"}, [f for f in found if f[1] != "function"]
