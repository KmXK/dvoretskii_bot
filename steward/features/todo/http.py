"""Mini App access to tasks in the viewer's chats."""
from dataclasses import asdict

from aiohttp import web

from steward.api.auth import require_user
from steward.features.todo.service import Todos


def _todos(request: web.Request) -> Todos:
    return Todos.for_user(request.app["repository"], require_user(request))


async def handle_todos(request: web.Request):
    return web.json_response([asdict(t) for t in _todos(request).list(include_done=True)])


async def handle_todo_update(request: web.Request):
    done = None  # Older clients sent an empty PATCH to toggle the task.
    try:
        todo_id = int(request.match_info["id"])
        if request.can_read_body:
            body = await request.json()
            if not isinstance(body, dict) or not isinstance(body.get("is_done"), bool):
                return web.json_response({"error": "is_done must be a boolean"}, status=400)
            done = body["is_done"]
    except ValueError:
        return web.json_response({"error": "invalid request"}, status=400)
    updated, _ = await _todos(request).set_done(todo_id, done)
    if updated is None:
        return web.json_response({"error": "not found"}, status=404)
    return web.json_response(asdict(updated))


def register_routes(app):
    app.router.add_get("/api/todos", handle_todos)
    app.router.add_patch("/api/todos/{id}", handle_todo_update)
