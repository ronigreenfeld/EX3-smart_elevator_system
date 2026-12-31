"""Local FastAPI + WebSocket + HTML5 Canvas real-time visualization server."""

from src.gui.server import app, create_app

__all__ = ["app", "create_app"]
