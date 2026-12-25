"""Which routes exist, who owns each and which scopes it asks for."""
from __future__ import annotations

from vexa_gateway.route_table.manifest import Assembly, ManifestError, RouteKey
from vexa_gateway.route_table.table import (ROUTE_SCOPES, SERVICES, UNSCOPED_ROUTES,
                                            required_scopes, route_key, undeclared_routes)

__all__ = [
    "Assembly",
    "ManifestError",
    "ROUTE_SCOPES",
    "RouteKey",
    "SERVICES",
    "UNSCOPED_ROUTES",
    "required_scopes",
    "route_key",
    "undeclared_routes",
]
