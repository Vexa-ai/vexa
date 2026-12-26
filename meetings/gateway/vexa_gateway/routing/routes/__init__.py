"""The gateway's routes, one module per part of the public surface.

Each module has one ``register(app, ...)`` that is handed what its handlers need. ``create_app`` calls them in
the order in which requests are matched.

What a handler's name and its comment say: the name is part of the published ``/openapi.json``, so it stays;
a docstring would be too, so what a route is for stands in a comment above it.
"""
