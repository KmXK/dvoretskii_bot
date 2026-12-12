"""Operations limited to the chats selected by the authenticated caller."""
from dataclasses import dataclass

from steward.data.models.todo_item import TodoItem
from steward.data.repository import Repository
from steward.framework import collection


@dataclass
class Todos:
    repository: Repository
    chat_ids: set[int]
    items = collection("todo_items")

    @classmethod
    def for_user(cls, repository: Repository, user_id: int):
        from steward.features.todo import TodoFeature

        user = next((u for u in repository.db.users if u.id == user_id and not u.is_bot), None)
        chats = {user_id}
        if user:
            chats.update(c for c in user.chat_ids or () if c < 0)
        return cls(repository, {c for c in chats if repository.is_capability_enabled(c, TodoFeature)})

    def list(self, *, include_done: bool = False) -> list[TodoItem]:
        return [t for t in self.items if t.chat_id in self.chat_ids and (include_done or not t.is_done)]

    def get(self, todo_id: int) -> TodoItem | None:
        item = self.items.find_by(id=todo_id)
        return item if item and item.chat_id in self.chat_ids else None

    async def set_done(self, todo_id: int, done: bool | None) -> tuple[TodoItem | None, bool]:
        item = self.get(todo_id)
        if item is None or item.is_done == done:
            return item, False
        item.is_done = not item.is_done if done is None else done
        await self.items.save()
        return item, True

    async def add(self, text: str) -> TodoItem:
        (chat_id,) = self.chat_ids
        if not text.strip():
            raise ValueError("Укажи текст задачи.")
        item = self.items.add(TodoItem(0, chat_id, text.strip()))
        await self.items.save()
        return item

    async def remove(self, todo_id: int) -> TodoItem | None:
        item = self.get(todo_id)
        if item:
            self.items.remove(item)
            await self.items.save()
        return item
