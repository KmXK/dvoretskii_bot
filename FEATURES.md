# Как добавить фичу

`Feature` объединяет связанные сценарии. У неё могут быть команды, кнопки, реакции, диалоги и инструменты агента. Любой из этих входов необязателен. Регистрацию, настройки и порядок обработки определяет [каталог](steward/features/catalog.py).

## Минимальный пример

```python
# steward/features/foo.py
from steward.framework import CommandInput, Feature, FeatureContext, subcommand


class FooFeature(Feature):
    command = "foo"
    description = "Посчитать вложения и символы в сообщении"

    @subcommand(comment=True)
    async def count(self, ctx: FeatureContext, content: CommandInput):
        chars = sum(len(part.full_text) for part in content.parts)
        await ctx.reply(f"Вложений — {len(content.attachments)}, символов — {chars}")
```

Добавь `Entry("foo.FooFeature", "foo", "chat_meta")` в этап `COMMANDS` в [каталоге фич](steward/features/catalog.py).

## Текст и вложения команды

Пользователь может написать `/foo` в подписи к фото, ответить командой на файл или сделать и то и другое. Во всех трёх случаях вызывается один метод. У каждого `@subcommand` третий параметр — `content: CommandInput`. При регистрации фреймворк проверяет его тип. Если подкоманде содержимое не нужно, например она открывает настройки, назови параметр `_content: CommandInput`.

- `content.current` — сообщение с командой. В `.text` остаётся текст после команды. С `comment=True` там только комментарий после аргументов. Например, для `@subcommand("<id:int>", comment=True)` и `/tunnel 4 привет` метод получит `id=4` и `content.current.text == "привет"`. Комментарий можно опустить.
- `content.reply` — сообщение, на которое ответили в том же чате, или `None`. Его текст и подпись целиком считаются данными.
- Если нужен один файл, перебирай `content.sources` от текущего сообщения к исходному и выбирай первый подходящий. `content.first_image()` проверяет картинку в этих двух сообщениях. Для перебора всего альбома используй `content.attachments`.
- Если нужны оба сообщения, как в `/announce`, бери `content.parts`. Сначала идёт исходное сообщение, затем команда с комментарием. Пустые части пропускаются. `part.full_text` учитывает подписи ко всему альбому, `part.message_ids` хранит порядок сообщений, `part.message` даёт доступ к сообщению Telegram.
- `content.attachments` объединяет вложения из обеих частей. У каждого есть `message_id`, `caption` и `source` (сообщение Bot API для одиночного файла или Telethon для элемента альбома). Фреймворк получает состав альбома, сами файлы скачивает обработчик по мере необходимости.

Аргументы берутся только из команды. Вложение без подписи в исходном сообщении тоже считается содержимым. Если команда принимает файл без текста, оставь текст необязательным. Для этого подходит `comment=True`, а `<text:rest>` требует хотя бы одно слово. Отдельный `@on_message` для подписи не нужен.

Если Telegram не вернул состав альбома, фреймворк сообщает об ошибке до вызова обработчика. Повтор одной команды в подписях к нескольким файлам запускает её один раз. При разных командах или разных значениях аргументов фреймворк просит оставить одну команду.

## Атрибуты класса

| Атрибут | Дефолт | Назначение |
|---|---|---|
| `command` | `None` | имя команды без `/`. `None` — Reactor (без команды) |
| `aliases` | `()` | алиасы: `aliases = ("featurerequest",)` для `/fr` |
| `description` | `""` | одна строка для `/help` и карты разработки |
| `only_admin` | `False` | вся фича только для админов |
| `listed_in_menu` | `True` | показывать команду в справке и меню Telegram. На доступ к команде это не влияет |
| `excluded_from_ai_router` | `False` | исключить все инструменты фичи из агента |
| `help_examples` | `[]` | примеры для `prompt()` |
| `custom_help` / `custom_prompt` | `None` | если не нравится автогенерация |

`help()` и `prompt()` собираются автоматически из `command + description + описаний подкоманд`.

## Инструменты агента

Импортируй `tool` из `steward.framework`. В существующей фиче достаточно метода. Имя, докстринг, типы и значения по умолчанию описывают операцию для модели. Второй реестр, отдельная схема JSON и правки промпта не нужны.

```python
@tool
async def todo_list(self, ctx):
    """Список открытых задач текущего чата с номерами."""
    return [{"id": t.id, "text": t.text} for t in self._tasks(ctx).list()]

@tool(confirm="Добавить задачу «{text}»?")
async def todo_add(self, ctx, text: str):
    """Добавить задачу в текущий чат."""
    task = await self._tasks(ctx).add(text)
    return f"Добавлена задача №{task.id}"
```

- Имя уникально для всего бота. После `self, ctx` допустимы именованные аргументы `str`, `int`, `float`, `bool` и строковые `Literal`. Автор и чат приходят из Telegram. Область данных и доступ к отдельному объекту проверяет сама фича.
- Для чтения хватает `@tool`. Верни минимум JSON-совместимых полей. Например, `todo_list` отдаёт номера и тексты, а модель считает задачи и сопоставляет их с напоминаниями. Одна выборка может обслуживать много вопросов.
- Для медленного чтения можно задать `@tool(status="Смотрю задачи…")`. Бот сам решает, когда показать эту строку. Не включай в неё личные данные.
- Отбирай данные до передачи модели. Автор может запросить собственные показатели по всем чатам. Для сведений о людях в группе ограничь выборку текущей группой, даже когда у автора есть другие общие чаты с ними. Для всего бота разрешены только агрегаты без идентификаторов и произвольных фильтров. См. [activity](steward/features/stats/activity.py).
- Для сведений, которые нельзя публиковать в группе, укажи `@tool(private=True)`. Например, личные долги доступны только в личке. Для фиксированного выбора вроде `Literal["me", "chat", "bot"]` схема и проверка аргумента формируются автоматически.
- Для дополнительного ограничения укажи `permission="..."`. Право должно быть у роли пользователя либо пользователь должен быть администратором бота. Фильтры владельца и чата сохраняются для администраторов.
- При изменении данных или отправке уведомлений укажи `confirm`. Это строка с именами аргументов либо синхронный метод с такой же сигнатурой. Для действия над объектом включи его номер и содержимое в превью, как в [задачах](steward/features/todo/__init__.py). После подтверждения верни текст для пользователя. Прикладную ошибку, которую можно показать, передай через `ValueError`.
- У инструмента и `@subcommand` разные входы. Применяй их к разным методам, вызывай одну общую операцию. Кнопки, пагинацию и ввод по шагам оставляй в Telegram.
- Проверь `make context FEATURE=todo` и [сквозные тесты](tests/test_feature_tools.py). Подробности работы цикла собраны в [docs/ai.md](docs/ai.md#агент-дворецкого).

## Подкоманды (subcommand DSL)

```python
@subcommand("",                      description="без аргументов")
@subcommand("list",                  description="литерал")
@subcommand("punishment today",      description="многословный литерал")
@subcommand("<n:int>",               description="одно число")
@subcommand("done <id:int>",         description="литерал + параметр")
@subcommand("add <coeff:int> <title:rest>", description="несколько параметров")
@subcommand("<id:int> priority <p:int>", description="литерал в середине")
@subcommand("<text:rest>", catchall=True)
@subcommand(re.compile(r"^complex .*"))   # escape hatch для сложного regex
```

Типы: `int`, `float`, `str` (одно слово), `rest` (всё до конца, только последний), `literal[a|b|c]`.

Опции: `description=` (для help), `admin=True` (per-subcommand), `catchall=True` (последняя в очереди матчинга).

## Repository через Collection

```python
class FooFeature(Feature):
    items = collection("foo_items")            # ListCollection[FooItem]
    admin_ids = collection("admin_ids")        # SetCollection[int]
    cache = collection("data_offsets")         # DictCollection[str, float]
```

Тип определяется по runtime-типу поля `Database`.

**ListCollection** (для list[Model] с `id`):
- `.all()`, `.filter(**kw)`, `.find_by(**kw)`, `.find_one(predicate)`
- `.add(item)` — авто-присваивает `id`
- `.remove(item)`, `.remove_where(**kw)`, `.replace_all(items)`, `.next_id()`, `.sort_by(key)`
- `await .save()`

**SetCollection** (для set[primitive]):
- `.add(x) -> bool`, `.remove(x) -> bool`, `.contains(x)`, `x in coll`
- `.add_many([...])`, `.remove_many([...])`
- `await .save()`

**DictCollection** (для dict[K, V]):
- `.get(k)`, `.set(k, v)`, `.pop(k)`, `.contains(k)`
- `.keys()`, `.values()`, `.items()`
- `await .save()`

## Inline‑кнопки и callback‑схемы

Типизированный callback (предпочтительно):

```python
@on_callback("todo:reward",
             schema="<answer:literal[yes|no]>|<todo_id:int>|<initiator:int>",
             access=INITIATOR_ONLY)
async def on_reward(self, ctx, answer, todo_id, initiator):
    if answer == "no":
        await ctx.delete_or_clear_keyboard()
        return
    await self.start_wizard("ask_reward", ctx, todo_id=todo_id)
```

Кнопки строятся через фабрику, привязанную к схеме (типы и имена проверяются на этапе сборки):

```python
cb = self.cb("todo:reward")
kb = Keyboard.row(
    cb.button("Да",  answer="yes", todo_id=5, initiator=ctx.user_id),
    cb.button("Нет", answer="no",  todo_id=5, initiator=ctx.user_id),
)
await ctx.reply("Засчитать?", keyboard=kb)
```

Имя callback'а — `feature:action`. Поля схемы — через `|`.

### Access policy

`@on_callback` и `@wizard` принимают параметр `access: AccessPolicy` (по умолчанию `OPEN` — кнопкой может пользоваться любой). Доступные политики:

- `OPEN` — без ограничений.
- `INITIATOR_ONLY` (или `initiator_only("field")` для другого имени поля) — кнопка работает только у юзера с `ctx.user_id == kwargs["initiator"]`. Поле должно быть в схеме и заполняться при создании кнопки.
- `resource_author("field", admin_bypass=False)` — доступ только у автора ресурса. Фреймворк парсит `kwargs[field]`, вызывает `Feature.resolve_owner(field, value) -> int | None` (его нужно переопределить в фиче) и сравнивает с `ctx.user_id`.

Пример (`/bills`):
```python
@on_callback("bills:edit", schema="<bill_id:int>",
             access=resource_author("bill_id", admin_bypass=True))
async def on_edit(self, ctx, bill_id): ...

def resolve_owner(self, field: str, value):
    if field == "bill_id":
        bill = self.repository.get_bill_v2(int(value))
        person = bill and self.repository.get_bill_person(bill.author_person_id)
        return person.telegram_id if person and person.telegram_id else None
    return None
```

Если проверка не прошла, фреймворк сам шлёт `toast` (или `reply` для не-callback контекста) и не вызывает обработчик.

## Pagination

**Декоратор `@paginated` + метод `Feature.paginate(ctx, name, metadata=)`** — единый API. Фреймворк сам регистрирует callback под капотом.

```python
class TodoFeature(Feature):
    @subcommand("")
    async def list_(self, ctx, _content: CommandInput):
        await self.paginate(ctx, "todos", metadata=str(ctx.chat_id))

    @paginated("todos", per_page=10, header="События")
    def todos_page(self, ctx, metadata: str):
        chat_id = int(metadata)
        items = [t for t in self.todos if t.chat_id == chat_id and not t.is_done]
        render = lambda batch: format_lined_list([(t.id, t.text) for t in batch])
        return items, render
```

Функция возвращает `(items, render)` или `(items, render, extra_keyboard)` — если нужны фильтры/доп.кнопки под пагинацией.

Опции `@paginated`: `per_page=10`, `header=""`, `empty_text="Список пуст"`, `parse_mode="markdown"|"HTML"|None`.

Дополнительные кнопки можно построить через `self.page_button(name, label, metadata=, page=0)` — например, для фильтров:

```python
@paginated("frs", per_page=15, header="Фича-реквесты")
def frs_page(self, ctx, metadata: str):
    items = sorted(filter(_filter_for(metadata), self.feature_requests.all()), key=...)
    render = lambda batch: format_lined_list([(fr.id, fmt(fr)) for fr in batch])
    extra = Keyboard.row(*[
        self.page_button("frs", label, metadata=str(f.value), page=0)
        for label, f in _OPTIONS if f != _Filter(int(metadata))
    ])
    return items, render, extra
```

## Wizard (декларативная сессия)

Всё, что состоит из «спросить значения → сделать что-то» — декларативно через `@wizard`. Активация всегда через `await self.start_wizard("name", ctx, **initial_state)` — фреймворк сам разворачивает первый шаг.

```python
from steward.framework import CommandInput, Feature, ask, ask_message, choice, confirm, step, subcommand, wizard

class FooFeature(Feature):
    @subcommand("done <id:int>")
    async def done(self, ctx, _content: CommandInput, id):
        ...
        await self.start_wizard("ask_reward", ctx, todo_id=id)

    @wizard(
        "ask_reward",
        ask("name", "Название достижения", validator=non_empty),
        ask("emoji", "Эмодзи достижения", validator=extract_emoji),
        ask_message("photo", "Пришли фото",
                    filter=lambda m: bool(m.photo),
                    transform=lambda m: m.photo[-1]),
        choice("kind", "Тип?", [("public", "Публичное"), ("private", "Личное")]),
        confirm("ok", "Сохранить?"),
    )
    async def on_done(self, ctx, name, emoji, photo, kind, ok, todo_id):
        # state = всё что собрали + initial kwargs из start_wizard (todo_id)
        ...
```

### Виды шагов

| Шаг | Что делает |
|---|---|
| `ask(key, q, validator=)` | спрашивает текст; результат — строка после валидации |
| `ask_message(key, q, filter=, transform=, error=)` | ждёт сообщение, удовлетворяющее `filter`; `transform` извлекает что нужно (фото, голос, форвард). `error` — что ответить при невалидном вводе |
| `choice(key, q, options=[(label, value), ...])` | inline-кнопки; результат — выбранное `value` |
| `confirm(key, q)` | сахар над `choice` с Да/Нет → bool |
| `step(key, custom_step_instance)` | подмешать произвольный `Step` (когда нужна сложная нелинейная логика — см. ниже) |

Условные шаги: `ask(..., when=lambda state: bool(state.get("...")))` — выполняется только если предикат истинен. Иначе шаг пропускается.

Динамический вопрос: `ask(key, lambda state: f"...{state['name']}...", ...)`.

### Iteration через рекурсию

Wizard не имеет встроенной петли, но `start_wizard` можно вызывать из `on_done`, передавая обновлённое состояние:

```python
@subcommand("")
async def infinite(self, ctx, _content: CommandInput):
    await self.start_wizard("loop", ctx, repeat=-1, current=0)

@wizard("loop", ask_message("msg", "Пришли сообщение", filter=...))
async def on_done(self, ctx, msg, repeat, current):
    ...
    if repeat == -1 or current + 1 < repeat:
        await self.start_wizard("loop", ctx, repeat=repeat, current=current + 1)
```

## Кастомный Step внутри wizard

Когда нужна нелинейная логика (intermediate buttons, perpetual loop) — пишешь свой `Step` и вкладываешь в wizard через `step("key", _MyStep())`:

```python
from steward.session.step import Step

class _GptStep(Step):
    async def chat(self, context):
        # context — ChatStepContext (= ChatBotContext + session_context)
        # вернуть True чтобы перейти к следующему шагу
        ...

    async def callback(self, context):
        return context.callback_query.data == "stop"

    def stop(self):
        ...

class PashaFeature(Feature):
    @subcommand("")
    async def start(self, ctx, _content: CommandInput):
        await self.start_wizard("chat", ctx)

    @wizard("chat", step("gpt", _GptStep()))
    async def on_done(self, ctx, **state):
        pass
```

`SessionHandlerBase` напрямую больше не нужен — для всех новых сессий используй `start_wizard` + `step()`.

## Reactor — фича без команды

```python
class CurseMetricFeature(Feature):
    curse_words = collection("curse_words")

    @on_message
    async def count(self, ctx) -> bool:
        if ctx.message is None: return False
        ...
        return False  # не блокирует цепочку
```

`@on_message` обрабатывает обычные сообщения. Зарегистрированные команды в тексте и подписи попадают к обработчику команды и служебным обработчикам.
`@on_reaction` — на любую реакцию.

Reactor сидит в bucket `EARLY` (мониторы) или `LATE` (fallback'и).

**Несколько `@on_message` / `@on_reaction` в одной фиче:** вызываются в порядке определения в исходнике (Python 3.7+ сохраняет порядок в `__dict__`, фреймворк это уважает). Первый, вернувший `True`, останавливает цепочку — и в рамках фичи, и для глобального диспетчера. Возврат `False`/`None` отдаёт ход следующему хендлеру внутри фичи. Если все вернули `False/None` — `Bot._action()` идёт к следующей фиче.

## on_init — однократный setup

```python
class CurseFeature(Feature):
    @on_init
    async def _setup_digest(self):
        if any(isinstance(a, CursePunishmentDigestDelayedAction)
               for a in self.delayed_actions):
            return
        self.delayed_actions.add(CursePunishmentDigestDelayedAction(...))
        await self.delayed_actions.save()
```

## FeatureContext API

Поля: `update`, `repository`, `bot`, `client`, `metrics`, `message`, `callback_query`, `reaction`.

Shortcuts: `chat_id`, `user_id`, `username`, `is_callback`.

Методы:
- `await ctx.reply(text, keyboard=, html=, markdown=)` — ответить
- `await ctx.edit(text=None, keyboard=)` — редактировать сообщение из callback
- `await ctx.toast(text, alert=False)` — короткий тост в callback
- `await ctx.delete_or_clear_keyboard()` — удалить или хотя бы убрать клаву
- `await ctx.send_to(chat_id, text, ...)` — отправить в произвольный чат

## Регистрация и настройки

Порядок вызова, доступность фичи в настройках и связь с другими обработчиками задаёт одна запись в [каталоге](steward/features/catalog.py). Выбор этапа и правила регистрации описаны в [руководстве разработчика](CONTRIBUTING.md).

Ключ `Entry.key` хранится в настройках чатов. Для команды с переключателем укажи группу в `category`. Для вспомогательного обработчика укажи ключ основной команды в `shares`, чтобы оба подчинялись одному переключателю.

Permission — gate на конкретную подкоманду:

```python
@subcommand("done <ids:rest>",
            description="Закрыть FR",
            permission="feature_request.status")
async def cmd_done(self, ctx, _content: CommandInput, ids): ...
```

Логика gating'а (см. `Repository.has_permission`):
- если permission `None` → открыто всем
- если global-admin → всегда `True` (биппас)
- если permission ни в одной роли (`gated_permissions()` пустая) → открыто всем
- иначе нужна роль с этой permission

UI редактирования ролей — `/settings → 🎭 Роли` (global-admin only) или web `/settings`.

## Тесты

Проверь обычный текст, команду в подписи, ответ на вложение и оба источника вместе. Фикстура `telegram_command` собирает настоящее обновление Telegram и записывает вызовы Bot API без сети.

```python
import pytest
from steward.features.foo import FooFeature

file = {"document": {"file_id": "doc", "file_unique_id": "doc"}}


@pytest.mark.parametrize("current,reply,count", [
    (None, None, 0), (file, None, 1), (None, file, 1), (file, file, 2),
])
async def test_count(telegram_command, current, reply, count):
    ctx, request = telegram_command("foo", current=current, reply=reply, args="текст")
    assert await FooFeature().chat(ctx)
    assert f"Вложений — {count}, символов — 5" in request.calls[-1][1]["text"]
```

Общие проверки есть в [test_command_input.py](tests/test_command_input.py). В тестах своей фичи проверь, какие файлы и подписи она использовала.

Для admin-only подкоманд: `repo.db.admin_ids = {12345}`.

Unit-тесты на DSL/callback parser — `tests/test_framework_*.py`.

## Структура файла фичи

Маленькая фича — один файл `features/foo.py`. Большая (≥400 строк) — пакет:

```
features/foo/
  __init__.py        # class FooFeature(Feature) — все @subcommand/@on_callback/@wizard/@paginated
  pure_functions.py  # бизнес-логика, парсеры, форматирование
  custom_steps.py    # custom Step'ы для @wizard(step("name", _MyStep()))
```

Эталоны:
- `features/admin.py` — минимальный CRUD с SetCollection
- `features/curse.py` — много подкоманд + on_init
- [`todo`](steward/features/todo/__init__.py) — wizard + on_callback + paginated
- [`me`](steward/features/me/__init__.py) — paginated с extra_keyboard
- [`feature_request`](steward/features/feature_request/__init__.py) — paginated с фильтр-кнопками через `page_button()`
- `features/multiply.py` — wizard с `ask_message` для голоса
- [`pasha.py`](steward/features/pasha.py) — пример диалоговой AI-персоны
- `features/subscribe/` — wizard со `step()` для нелинейного потока
- `features/bills/` — большой пакет с pagination + 3 wizard'а
- `features/tunnel.py` — кросс-чат туннели: `@on_callback` с подтверждением чатадмина + `@on_message` для реплаев

## Что НЕ делать

- **Не наследовать `Handler` напрямую** — используй `Feature`.
- **Не наследовать `SessionHandlerBase`** — используй `@wizard` + `step()` для любой сессионной логики.
- **Не писать `data.split("|")`** — типизированная схема в `@on_callback` всё парсит.
- **Не строить inline-кнопки руками** через `InlineKeyboardMarkup([[InlineKeyboardButton(...)]])` — используй `Keyboard.row(self.cb("name").button("text", **kwargs))`.
- **Не писать `next((x for x in repo.db.X if x.id == y), None)`** — используй `Collection.find_by(id=y)`.
- **Не писать комменты** про то «что делает код» — имена и сигнатуры должны говорить сами за себя.
