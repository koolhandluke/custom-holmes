"""
Custom Holmes entrypoint.

Imports the upstream server module (which registers all standard routes and
initialises config/dal/tracer at module level), then registers the Spinnaker
shim router before starting uvicorn.

Upstream server.py is never modified — only this thin wrapper changes.
"""
import server  # noqa: F401 — side-effects: logging, config, dal, app, all routes
from server_extension import create_spinnaker_router

server.app.include_router(
    create_spinnaker_router(server.config, server.dal, server.server_tracer)
)

if __name__ == "__main__":
    server.main()
