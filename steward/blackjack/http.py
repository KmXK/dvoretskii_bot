"""HTTP endpoints for blackjack."""
from steward.blackjack.room_manager import blackjack_ws_handler


def register_routes(app):
    app.router.add_get("/ws/blackjack", blackjack_ws_handler)
