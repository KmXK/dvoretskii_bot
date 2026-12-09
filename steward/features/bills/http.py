"""HTTP endpoints for bills."""
import datetime
import logging
import re

from aiohttp import web

from steward.api.auth import session_user_id
from steward.data.repository import Repository
from steward.framework.share import prepare_share, upload_share_image

logger = logging.getLogger(__name__)


def _session_user_id(request: web.Request) -> int | None:
    """Helper alias for handlers — middleware already enforces 401 if absent."""
    return session_user_id(request)


def _get_tg_user_from_request(request: web.Request) -> dict | None:
    """Build a tg_user-like dict from the session cookie. Looks up the username
    in the repo so legacy handlers that read `tg_user.get("first_name")` /
    `tg_user.get("username")` keep working."""
    uid = session_user_id(request)
    if uid is None:
        return None
    repository: Repository = request.app["repository"]
    user = next((u for u in repository.db.users if u.id == uid), None)
    return {
        "id": uid,
        "username": (user.username if user else None) or "",
        "first_name": (user.username if user else "") or "",
    }


def _bill_person_delete_error(repository: Repository, person, user_id: int) -> str | None:
    from steward.data.models.bill_v2 import PaymentStatus

    if person.telegram_id is not None:
        return "Участник привязан к Telegram"
    if person.created_by_telegram_id != user_id:
        return "Удалить можно только созданного тобой участника"
    for bill in repository.db.bills_v2:
        if bill.closed:
            continue
        if person.id in {bill.author_person_id, *bill.participants} or any(
            person.id == tx.creditor or any(person.id in assignment.debtors for assignment in tx.assignments)
            for tx in bill.transactions
        ):
            return "Участник есть в открытом счёте"
    if any(
        payment.status == PaymentStatus.PENDING and person.id in (payment.debtor, payment.creditor)
        for payment in repository.db.bill_payments_v2
    ):
        return "У участника есть неподтверждённый платёж"
    return None


def _serialize_bill_person(p, repository=None, user_id=None) -> dict:
    delete_error = _bill_person_delete_error(repository, p, user_id) if repository is not None and user_id is not None else None
    return {
        "id": p.id,
        "display_name": p.display_name,
        "telegram_id": p.telegram_id,
        "telegram_username": p.telegram_username,
        "aliases": list(p.aliases),
        "has_payment_details": bool(p.description),
        "created_by_me": user_id is not None and p.created_by_telegram_id == user_id,
        "deleted": p.deleted_at is not None,
        "can_delete": repository is not None and user_id is not None and p.deleted_at is None and delete_error is None,
        "delete_block_reason": delete_error,
    }


def _serialize_assignment(asg) -> dict:
    return {
        "unit_count": asg.unit_count,
        "debtors": list(asg.debtors),
        "denominator": getattr(asg, "denominator", 1) or 1,
    }


def _settled_pairs(bill_payments: list) -> set:
    """Пары (должник, кредитор), по которым есть подтверждённый платёж."""
    from steward.data.models.bill_v2 import PaymentStatus
    return {
        (p.debtor, p.creditor)
        for p in bill_payments
        if p.status in PaymentStatus.SETTLED
    }


def _tx_payment_locked(tx, settled_pairs: set) -> bool:
    """Позиция заблокирована для правки, если по любой её паре должник→кредитор
    уже прошёл подтверждённый платёж."""
    if not settled_pairs:
        return False
    debtors = {d for a in tx.assignments for d in a.debtors}
    return any((d, tx.creditor) in settled_pairs for d in debtors)


def _bill_settled_pairs(repository: "Repository", bill) -> set:
    bill_payments = [p for p in repository.db.bill_payments_v2 if bill.id in p.bill_ids]
    return _settled_pairs(bill_payments)


def _locked_people(bill, settled_pairs: set) -> set:
    """Люди (должники + плательщик), завязанные на оплаченные позиции —
    их нельзя убрать из состава, а плательщика по их позициям нельзя сменить."""
    people: set = set()
    for tx in bill.transactions:
        if _tx_payment_locked(tx, settled_pairs):
            people.add(tx.creditor)
            for a in tx.assignments:
                people.update(a.debtors)
    return people


def _serialize_transaction(tx, locked: bool = False) -> dict:
    return {
        "id": tx.id,
        "item_name": tx.item_name,
        "creditor": tx.creditor,
        "unit_price_minor": tx.unit_price_minor,
        "quantity": tx.quantity,
        "assignments": [_serialize_assignment(a) for a in tx.assignments],
        "added_by_person_id": tx.added_by_person_id,
        "source": tx.source,
        "created_at": tx.created_at.isoformat() if tx.created_at else None,
        "incomplete": tx.incomplete,
        "locked": locked,
    }


def _serialize_payment_v2(p) -> dict:
    return {
        "id": p.id,
        "debtor": p.debtor,
        "creditor": p.creditor,
        "amount_minor": p.amount_minor,
        "currency": p.currency,
        "status": p.status,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "settled_at": p.settled_at.isoformat() if getattr(p, "settled_at", None) else None,
        "bill_ids": list(p.bill_ids),
        "is_refund": getattr(p, "is_refund", False),
    }


def _serialize_payment_result(payment, settlement) -> dict:
    payload = _serialize_payment_v2(payment)
    auto_confirmed = payment.status == "auto_confirmed"
    if settlement is None:
        return {
            **payload,
            "auto_confirmed": auto_confirmed,
            "allocations": [],
            "residual_minor": 0,
            "auto_closed_bill_ids": [],
        }

    payload["auto_confirmed"] = auto_confirmed
    payload["allocations"] = [
        {
            "bill_id": bill_id,
            "amount_minor": amount,
        }
        for bill_id, amount in settlement.allocations
    ]
    payload["residual_minor"] = settlement.residual_minor
    payload["auto_closed_bill_ids"] = [
        bill.id
        for bill in settlement.auto_closed
    ]
    return payload


def _request_bill_person(repository: Repository, tg_user: dict):
    return repository.get_or_create_bill_person(
        telegram_id=int(tg_user["id"]),
        display_name=(
            tg_user.get("first_name")
            or tg_user.get("username")
            or str(tg_user["id"])
        ),
        username=tg_user.get("username"),
    )[0]


def _positive_payment_amount(data: dict) -> int | None:
    try:
        amount = int(data.get("amount_minor", 0))
    except (TypeError, ValueError):
        return None

    return amount if amount > 0 else None


def _payment_currency(data: dict) -> str | None:
    currency = str(data.get("currency") or "BYN").strip().upper()
    return currency if len(currency) == 3 and currency.isalpha() else None


def _payment_bill_ids(data: dict, available_bill_ids: list[int]) -> list[int] | None:
    raw_bill_ids = data.get("bill_ids")
    if raw_bill_ids is None or raw_bill_ids == []:
        return available_bill_ids

    if not isinstance(raw_bill_ids, list):
        return None

    try:
        requested_bill_ids = {int(bill_id) for bill_id in raw_bill_ids}
    except (TypeError, ValueError):
        return None

    if not requested_bill_ids.issubset(set(available_bill_ids)):
        return None

    return [
        bill_id
        for bill_id in available_bill_ids
        if bill_id in requested_bill_ids
    ]


def _payment_details_payload(person) -> dict:
    return {
        "person_id": person.id,
        "payment_details": person.description,
    }


def _serialize_bill_v2(
    bill,
    payments: list,
    debts: dict | None = None,
    applied_credit_minor: int = 0,
    applied_offset_minor: int = 0,
) -> dict:
    bill_payments = [p for p in payments if bill.id in p.bill_ids]
    settled = _settled_pairs(bill_payments)
    return {
        "id": bill.id,
        "name": bill.name,
        "author_person_id": bill.author_person_id,
        "participants": list(bill.participants),
        "transactions": [_serialize_transaction(tx, _tx_payment_locked(tx, settled)) for tx in bill.transactions],
        "currency": bill.currency,
        "origin_chat_id": bill.origin_chat_id,
        "created_at": bill.created_at.isoformat() if bill.created_at else None,
        "updated_at": bill.updated_at.isoformat() if bill.updated_at else None,
        "closed": bill.closed,
        "closed_at": bill.closed_at.isoformat() if bill.closed_at else None,
        "distribution_status": getattr(bill, "distribution_status", "final"),
        "collection_context": list(getattr(bill, "collection_context", [])),
        "payments": [_serialize_payment_v2(p) for p in bill_payments],
        "debts": debts,
        "applied_credit_minor": applied_credit_minor,
        "applied_offset_minor": applied_offset_minor,
    }


def _serialize_bill_credit(key: tuple[str, str, str], amount_minor: int) -> dict:
    debtor, creditor, currency = key
    return {
        "debtor": debtor,
        "creditor": creditor,
        "currency": currency,
        "amount_minor": amount_minor,
    }


def _serialize_suggestion(s) -> dict:
    return {
        "id": s.id,
        "bill_id": s.bill_id,
        "proposed_by_person_id": s.proposed_by_person_id,
        "proposed_tx": [_serialize_transaction(tx) for tx in s.proposed_tx],
        "status": s.status,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "decided_by_person_id": s.decided_by_person_id,
        "decided_at": s.decided_at.isoformat() if s.decided_at else None,
    }


def _check_bill_access(
    bill,
    tg_user_id: int,
    repository: Repository,
    mode: str = "view",
) -> tuple[bool, str | None]:
    """Mode: view | edit | close | merge.
    Returns (allowed, error_message)."""
    if not tg_user_id:
        return False, "no auth"
    is_admin = repository.is_admin(tg_user_id)
    person = repository.get_bill_person_by_telegram_id(tg_user_id)
    pid = person.id if person else None

    is_author = pid is not None and pid == bill.author_person_id
    is_participant = pid is not None and pid in bill.participants

    if mode == "view":
        if is_admin or is_author or is_participant:
            return True, None
        return False, "no access"
    if mode == "edit":
        if is_admin or is_author:
            return True, None
        return False, "only author/admin can edit"
    if mode == "close" or mode == "merge":
        if is_admin or is_author:
            return True, None
        return False, "only author/admin"
    return False, "unknown mode"


def _bills_visible_for_user(repository: Repository, tg_user_id: int, scope_all: bool = False) -> list:
    person = repository.get_bill_person_by_telegram_id(tg_user_id)
    is_admin = repository.is_admin(tg_user_id)
    if scope_all and is_admin:
        user = next((u for u in repository.db.users if u.id == tg_user_id), None)
        admin_chat_ids = set(user.chat_ids) if user else set()
        return [
            b for b in repository.db.bills_v2
            if (person and (person.id == b.author_person_id or person.id in b.participants))
            or (b.origin_chat_id in admin_chat_ids)
        ]
    if person:
        return repository.get_bills_v2_for_person(person.id)
    return []


async def handle_bills_list(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    scope = request.query.get("scope", "")
    bills = _bills_visible_for_user(repository, int(tg_user["id"]), scope == "all")
    payments = repository.db.bill_payments_v2
    from steward.helpers.bills_money import compute_bill_balance_details

    applied_offsets = {}
    balances, credits, applied_credits = compute_bill_balance_details(
        repository.db.bills_v2,
        payments,
        applied_offsets=applied_offsets,
    )
    person = repository.get_bill_person_by_telegram_id(int(tg_user["id"]))
    person_id = person.id if person else None
    visible_persons = repository.bill_persons_visible_to_user(int(tg_user["id"]), include_deleted=True)
    return web.json_response({
        "bills": [
            _serialize_bill_v2(
                bill,
                payments,
                balances.get(bill.id, {}),
                applied_credits.get(bill.id, 0),
                applied_offsets.get(bill.id, 0),
            )
            for bill in bills
        ],
        "persons": [_serialize_bill_person(p) for p in visible_persons],
        "credits": [
            _serialize_bill_credit(key, amount)
            for key, amount in credits.items()
            if person_id in key[:2]
        ],
    })


async def handle_bills_history(request: web.Request):
    from asyncio import to_thread
    from copy import deepcopy

    from steward.helpers.bills_history import build_debt_history

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)

    person = repository.get_bill_person_by_telegram_id(int(tg_user["id"]))
    if person is None:
        return web.json_response({"events": [], "balances": [], "persons": [], "person_id": None})

    bills = repository.get_bills_v2_for_person(person.id)
    payments = [
        payment
        for payment in repository.db.bill_payments_v2
        if person.id in (payment.debtor, payment.creditor)
    ]
    bills, payments = deepcopy((bills, payments))
    history = await to_thread(build_debt_history, bills, payments, person.id)
    person_ids = {person.id}
    for event in history["events"]:
        person_ids.update((event["debtor"], event["creditor"]))

    history["person_id"] = person.id
    history["persons"] = [
        {"id": item.id, "display_name": item.display_name}
        for item in repository.db.bill_persons
        if item.id in person_ids
    ]
    return web.json_response(history)


async def handle_bills_get(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "view")
    if not ok:
        return web.json_response({"error": err}, status=403)
    from steward.helpers.bills_money import compute_bill_balance_details

    payments = repository.db.bill_payments_v2
    applied_offsets = {}
    balances, _, applied_credits = compute_bill_balance_details(
        repository.db.bills_v2,
        payments,
        applied_offsets=applied_offsets,
    )
    return web.json_response(
        _serialize_bill_v2(
            bill,
            payments,
            balances.get(bill.id, {}),
            applied_credits.get(bill.id, 0),
            applied_offsets.get(bill.id, 0),
        )
    )


async def handle_bill_activity(request: web.Request):
    from steward.api.bill_activity import serialize_bill_activity

    repository: Repository = request.app["repository"]
    user = _get_tg_user_from_request(request)
    if not user:
        return web.json_response({"error": "auth required"}, status=401)

    bill = repository.get_bill_v2(int(request.match_info["id"]))
    if bill is None:
        return web.json_response({"error": "not found"}, status=404)

    allowed, error = _check_bill_access(bill, int(user["id"]), repository, "view")
    if not allowed:
        return web.json_response({"error": error}, status=403)

    try:
        limit = min(200, max(1, int(request.query.get("limit", 50))))
        offset = max(0, int(request.query.get("offset", 0)))
    except (TypeError, ValueError):
        return web.json_response({"error": "invalid pagination"}, status=400)

    events = [event for event in reversed(repository.db.bill_activity) if event.bill_id == bill.id]
    return web.json_response({
        "events": [serialize_bill_activity(event, repository) for event in events[offset:offset + limit]],
        "has_more": offset + limit < len(events),
    })


async def _ensure_visible_bill_people(repository: Repository, user_id: int):
    changed = False
    for user in repository.users_visible_to_user(user_id):
        existing = repository.get_bill_person_by_telegram_id(user.id)
        _, updated = repository.get_or_create_bill_person(
            telegram_id=user.id,
            display_name=existing.display_name if existing else user.first_name or user.username or str(user.id),
            username=user.username,
        )
        changed |= updated
    if changed:
        await repository.save()


def _resolve_bill_participants(
    repository: "Repository",
    caller,
    entries,
    visible_person_ids: set[str],
) -> list[str]:
    """Resolve a web guest list to ordered BillPerson ids (caller always first).

    Each entry is {person_id} for someone known, or {name}/{username} to add ad-hoc.
    Creates/finds persons as needed; dedups while preserving order.
    """
    participant_ids: list[str] = [caller.id]

    def _add(pid: str | None):
        if pid and pid not in participant_ids:
            participant_ids.append(pid)

    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("person_id"):
            p = repository.get_bill_person(entry["person_id"])
            allowed = p and p.deleted_at is None and (
                p.id in visible_person_ids
                or (p.telegram_id is None and p.created_by_telegram_id == caller.telegram_id)
            )
            _add(p.id if allowed else None)
        elif entry.get("username"):
            uname = str(entry["username"]).lstrip("@").strip()
            if not uname:
                continue
            person = next(
                (
                    person
                    for person in repository.db.bill_persons
                    if person.id in visible_person_ids
                    and person.telegram_username
                    and person.telegram_username.lower() == uname.lower()
                ),
                None,
            )
            if not person:
                person, _ = repository.get_or_create_anonymous_person(f"@{uname}", created_by_telegram_id=caller.telegram_id)
            _add(person.id)
        elif entry.get("name"):
            name = str(entry["name"]).strip()
            if not name:
                continue
            person, _ = repository.get_or_create_anonymous_person(name, created_by_telegram_id=caller.telegram_id)
            _add(person.id)

    return participant_ids


async def handle_bills_resolve_people(request: web.Request):
    """POST /api/bills/resolve-people — разрезолвить состав ДО создания счёта.

    Тело `{participants:[{person_id}|{name}|{username}]}` → `{people:[{id,
    display_name, username}]}` (автор первым). Мини-апп показывает это
    подтверждающим списком на шаге «люди» и выбирает плательщика по реальному id.
    """
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    await _ensure_visible_bill_people(repository, int(tg_user["id"]))
    caller, _ = repository.get_or_create_bill_person(
        telegram_id=int(tg_user["id"]),
        display_name=tg_user.get("first_name") or tg_user.get("username") or str(tg_user["id"]),
        username=tg_user.get("username"),
    )
    data = await request.json()
    visible_person_ids = {
        person.id
        for person in repository.bill_persons_visible_to_user(int(tg_user["id"]))
    }
    ids = _resolve_bill_participants(
        repository,
        caller,
        data.get("participants"),
        visible_person_ids,
    )
    people = []
    for pid in ids:
        p = repository.get_bill_person(pid)
        if p:
            people.append({
                **_serialize_bill_person(p, repository, int(tg_user["id"])),
                "id": p.id,
                "display_name": p.display_name,
                "username": p.telegram_username or "",
            })
    await repository.save()
    return web.json_response({"people": people})


async def handle_bills_create(request: web.Request):
    from steward.data.models.bill_v2 import BillV2
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    data = await request.json()
    name = (data.get("name") or "").strip()
    if not name:
        return web.json_response({"error": "name required"}, status=400)
    currency = data.get("currency", "BYN")
    origin_chat_id = data.get("origin_chat_id")

    caller, _ = repository.get_or_create_bill_person(
        telegram_id=int(tg_user["id"]),
        display_name=tg_user.get("first_name") or tg_user.get("username") or str(tg_user["id"]),
        username=tg_user.get("username"),
    )

    user = next(
        (user for user in repository.db.users if user.id == int(tg_user["id"])),
        None,
    )
    if (
        origin_chat_id is not None
        and origin_chat_id != int(tg_user["id"])
        and (user is None or origin_chat_id not in (user.chat_ids or []))
    ):
        return web.json_response({"error": "origin chat is not available"}, status=403)

    await _ensure_visible_bill_people(repository, int(tg_user["id"]))
    if origin_chat_id is not None and origin_chat_id != int(tg_user["id"]):
        visible_persons = repository.bill_persons_for_chat(origin_chat_id)
    else:
        visible_persons = repository.bill_persons_visible_to_user(int(tg_user["id"]))
    participant_ids = _resolve_bill_participants(
        repository,
        caller,
        data.get("participants"),
        {person.id for person in visible_persons},
    )

    is_draft = bool(data.get("draft"))
    bill = BillV2(
        id=repository.get_next_bill_v2_id(),
        name=name,
        author_person_id=caller.id,
        participants=participant_ids,
        transactions=[],
        currency=currency,
        origin_chat_id=origin_chat_id,
        updated_at=datetime.datetime.now(),
        distribution_status="draft" if is_draft else "final",
    )
    repository.db.bills_v2.append(bill)
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_circle(request: web.Request):
    """GET /api/bills/circle — близкое окружение для нового счёта.

    Кандидаты: BillPerson из общих с тобой чатов + те, с кем уже делил счета
    (ранжируются выше). Форма как у tennis_routes.list_opponents.
    """
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    me_tid = int(tg_user["id"])
    await _ensure_visible_bill_people(repository, me_tid)
    me_person = repository.get_bill_person_by_telegram_id(me_tid)
    my_person_id = me_person.id if me_person else None
    my_user = next((u for u in repository.db.users if u.id == me_tid), None)
    my_chats = set(getattr(my_user, "chat_ids", []) or [])
    users_by_id = {u.id: u for u in repository.db.users}

    cand: dict[str, dict] = {}

    def _ensure(p):
        if p.id == my_person_id:
            return None
        c = cand.get(p.id)
        if c is None:
            c = {
                **_serialize_bill_person(p, repository, me_tid),
                "id": p.id,
                "name": p.display_name,
                "username": p.telegram_username or "",
                "count": 0,
            }
            cand[p.id] = c
        return c

    for p in repository.bill_persons_visible_to_user(me_tid):
        if p.created_by_telegram_id == me_tid:
            _ensure(p)
        if not p.telegram_id:
            continue
        u = users_by_id.get(p.telegram_id)
        if not u or u.is_bot:
            continue
        if not set(getattr(u, "chat_ids", []) or []) & my_chats:
            continue
        _ensure(p)

    if my_person_id:
        for b in repository.db.bills_v2:
            if my_person_id not in b.participants:
                continue
            for pid in b.participants:
                if pid == my_person_id:
                    continue
                p = repository.get_bill_person(pid)
                if p and p.deleted_at is None:
                    c = _ensure(p)
                    if c:
                        c["count"] += 1

    ordered = sorted(
        cand.values(),
        key=lambda c: (-c["count"], (c["username"] or c["name"]).lower()),
    )
    return web.json_response({"people": ordered})


async def handle_bills_collect(request: web.Request):
    """POST /api/bills/{id}/collect — добавить кусок контекста (text|photo|voice).

    multipart: kind=text|photo|voice; text=<...> (для text) или file=<...> (фото/голос).
    OCR/расшифровка идут по байтам напрямую (без телеграма); результат аппендится в
    bill.collection_context тем же форматом, что чат-сессия.
    """
    import base64

    from steward.helpers.ocr import extract_text_from_image
    from steward.helpers.stt import transcribe_audio_bytes

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)

    kind = "text"
    text_val = ""
    file_bytes: bytes | None = None
    reader = await request.multipart()
    async for field in reader:
        if field.name == "kind":
            kind = (await field.read()).decode("utf-8").strip() or "text"
        elif field.name == "text":
            text_val = (await field.read()).decode("utf-8").strip()
        elif field.name == "file":
            buf = bytearray()
            while True:
                chunk = await field.read_chunk(64 * 1024)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > 25 * 1024 * 1024:
                    return web.json_response({"error": "file too large"}, status=413)
            file_bytes = bytes(buf)

    recognized = ""
    if kind == "text":
        if not text_val:
            return web.json_response({"error": "empty text"}, status=400)
        recognized = text_val
        bill.collection_context.append(f"[Текст]\n{text_val}")
    elif kind == "photo":
        if not file_bytes:
            return web.json_response({"error": "missing file"}, status=400)
        b64 = base64.standard_b64encode(file_bytes).decode("ascii")
        mime = "PNG" if file_bytes[:8] == b"\x89PNG\r\n\x1a\n" else "JPEG"
        recognized = await extract_text_from_image(b64, mime) or ""
        if not recognized:
            return web.json_response({"error": "не удалось распознать фото", "recognized": ""}, status=422)
        bill.collection_context.append(f"[Фото]\n{recognized}")
    elif kind == "voice":
        if not file_bytes:
            return web.json_response({"error": "missing file"}, status=400)
        recognized = await transcribe_audio_bytes(file_bytes) or ""
        if not recognized:
            return web.json_response({"error": "речь не распознана", "recognized": ""}, status=422)
        bill.collection_context.append(f"[Голосовое]\n{recognized}")
    else:
        return web.json_response({"error": "unknown kind"}, status=400)

    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response({
        "ok": True,
        "kind": kind,
        "recognized": recognized,
        "context_count": len(bill.collection_context),
    })


_CONTEXT_KIND_RE = re.compile(r"^\[(Текст|Фото|Голосовое)\]\n?", re.UNICODE)


async def handle_bills_collect_delete(request: web.Request):
    """DELETE /api/bills/{id}/collect/{index} — удалить кусок собранного контекста."""
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)
    index = int(request.match_info["index"])
    if index < 0 or index >= len(bill.collection_context):
        return web.json_response({"error": "index out of range"}, status=404)
    bill.collection_context.pop(index)
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response({"ok": True, "context_count": len(bill.collection_context)})


async def handle_bills_collect_edit(request: web.Request):
    """PATCH /api/bills/{id}/collect/{index} — поправить распознанный текст куска.

    body: {text}. Префикс типа ([Текст]/[Фото]/[Голосовое]) сохраняется.
    """
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)
    index = int(request.match_info["index"])
    if index < 0 or index >= len(bill.collection_context):
        return web.json_response({"error": "index out of range"}, status=404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    new_text = (body.get("text") or "").strip()
    if not new_text:
        return web.json_response({"error": "empty text"}, status=400)
    cur = bill.collection_context[index]
    m = _CONTEXT_KIND_RE.match(cur)
    prefix = f"[{m.group(1)}]\n" if m else ""
    bill.collection_context[index] = f"{prefix}{new_text}"
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response({"ok": True, "chunk": bill.collection_context[index]})


async def handle_bills_share_image(request: web.Request):
    """POST /api/bills/{id}/share-image — отрисовать итоговую раскидку картинкой и
    подготовить её к нативному шерингу (WebApp.shareMessage).

    Показываем товары и суммы участников, рисуем PNG, грузим в Telegram ради
    file_id, кладём prepared inline message. Возвращаем prepared_message_id.
    """
    import uuid as _uuid
    from io import BytesIO

    from PIL import Image
    from telegram import InlineQueryResultCachedDocument, InlineQueryResultCachedPhoto

    from steward.helpers.bill_image import render_bill_people_png
    from steward.helpers.bill_share import build_bill_share

    repository: Repository = request.app["repository"]
    bot = request.app.get("bot")
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    if bot is None:
        return web.json_response({"error": "bot unavailable"}, status=503)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "view")
    if not ok:
        return web.json_response({"error": err}, status=403)

    names = {p.id: p.display_name for p in repository.db.bill_persons}
    share = build_bill_share(bill, names)
    png = render_bill_people_png(bill.name, share["groups"], summary=share["summary"])
    with Image.open(BytesIO(png)) as image:
        as_document = (
            max(image.size) > 2560
            or image.width + image.height > 10000
            or max(image.size) > 20 * min(image.size)
            or len(png) > 10 * 1024 * 1024
        )

    uid = int(tg_user["id"])
    try:
        if as_document:
            file_id = await upload_share_image(bot, uid, png, filename=f"bill-{bill.id}.png")
            result = InlineQueryResultCachedDocument(
                id=_uuid.uuid4().hex,
                document_file_id=file_id,
                title=bill.name or "Счёт",
            )
        else:
            file_id = await upload_share_image(bot, uid, png)
            result = InlineQueryResultCachedPhoto(
                id=_uuid.uuid4().hex,
                photo_file_id=file_id,
            )
    except Exception as e:
        logger.warning("share-image: upload to %s failed: %s", uid, e)
        return web.json_response({"error": "не удалось подготовить картинку"}, status=502)

    try:
        prepared = await prepare_share(bot, uid, result)
    except Exception as e:
        logger.warning("share-image: save_prepared_inline_message failed: %s", e)
        return web.json_response({"error": "шеринг недоступен"}, status=502)

    return web.json_response({"prepared_message_id": prepared.id})


async def handle_bills_parse(request: web.Request):
    """POST /api/bills/{id}/parse — прогнать собранный контекст через AI.

    Извлекает позиции (нераспределённые) и участников из bill.collection_context,
    заменяет bill.transactions результатом (match-only по составу). Статус — draft.
    """
    from steward.data.models.bill_v2 import UNKNOWN_PERSON_ID
    from steward.features.bills import collect as bills_collect
    from steward.features.bills import parse as bills_parse

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)
    if _bill_settled_pairs(repository, bill):
        return web.json_response(
            {"error": "по счёту уже есть оплаты — перераспознавание позиций заблокировано"},
            status=409,
        )

    # Плательщик уже выбран на шаге «люди» — используем его как дефолтного кредитора
    # и НЕ переспрашиваем (вырезаем payer-вопросы из ответа AI).
    try:
        body = await request.json()
    except Exception:
        body = {}
    known_payer = body.get("payer_person_id")
    if known_payer and known_payer not in set(bill.participants):
        known_payer = None

    if not bill.collection_context:
        return web.json_response({"error": "нет контекста для разбора"}, status=400)

    result = await bills_collect.run_collect(
        repository,
        caller_tid=int(tg_user["id"]),
        origin_chat_id=bill.origin_chat_id,
        context_items=list(bill.collection_context),
    )
    if result is None:
        return web.json_response({"error": "AI не ответил, попробуй ещё раз"}, status=503)
    if not result.item_rows:
        return web.json_response({
            "error": "не нашёл позиций — добавь ещё контекста",
            "questions": result.questions,
        }, status=422)

    # The cast is already fixed on the «люди» step. parse is match-only: it may
    # only bind creditors/names to EXISTING participants — never create new persons
    # nor widen the circle. Anything that does not resolve to a participant stays
    # UNKNOWN (the user fixes the payer with the per-item dropdown).
    allowed = set(bill.participants)
    resolved = {
        key: pid for key, pid in result.resolved_map.items()
        if pid in allowed
    }

    txs = bills_parse.collect_rows_to_undistributed_transactions(result.item_rows, resolved)
    questions = result.questions
    if known_payer:
        # Дефолт оплаты известен → не оставляем UNKNOWN-кредиторов и убираем
        # «кто платил» из вопросов (пользователь уже ответил на шаге «люди»).
        for tx in txs:
            if not tx.creditor or tx.creditor == UNKNOWN_PERSON_ID:
                tx.creditor = known_payer
        questions = [q for q in questions if "плат" not in (q.get("text", "").lower())]
    bill.transactions = txs

    bill.currency = result.currency or bill.currency
    bill.distribution_status = "draft"
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response({
        "bill": _serialize_bill_v2(bill, repository.db.bill_payments_v2),
        "questions": questions,
    })


async def handle_bills_set_creditor(request: web.Request):
    """PUT /api/bills/{id}/creditor — назначить одного плательщика на весь счёт.

    Ставит `creditor` на ВСЕ позиции (один на счёт — модель веб-создания). Пустой
    person_id сбрасывает в UNKNOWN. Используется селектором «кто платил» в мастере.
    """
    from steward.data.models.bill_v2 import UNKNOWN_PERSON_ID
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)

    data = await request.json()
    pid = data.get("person_id") or UNKNOWN_PERSON_ID
    if pid != UNKNOWN_PERSON_ID and not repository.get_bill_person(pid):
        return web.json_response({"error": "person not found"}, status=404)

    settled = _bill_settled_pairs(repository, bill)
    if any(_tx_payment_locked(tx, settled) and tx.creditor != pid for tx in bill.transactions):
        return web.json_response(
            {"error": "по части позиций уже прошла оплата — плательщика всего счёта сменить нельзя"},
            status=409,
        )

    for tx in bill.transactions:
        if _tx_payment_locked(tx, settled):
            continue
        tx.creditor = pid
    if pid != UNKNOWN_PERSON_ID and pid not in bill.participants:
        bill.participants.append(pid)
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_set_participants(request: web.Request):
    """PUT /api/bills/{id}/participants — заменить состав, сохранив позиции.

    Тело `{participants:[{person_id}|{name}|{username}]}`. Резолвит как create
    (автор всегда в составе), чистит ссылки на удалённых: их creditor → UNKNOWN,
    из debtors убираются. Транзакции/распределение в остальном не трогаются.
    """
    from steward.data.models.bill_v2 import UNKNOWN_PERSON_ID
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)

    await _ensure_visible_bill_people(repository, int(tg_user["id"]))
    caller, _ = repository.get_or_create_bill_person(
        telegram_id=int(tg_user["id"]),
        display_name=tg_user.get("first_name") or tg_user.get("username") or str(tg_user["id"]),
        username=tg_user.get("username"),
    )
    data = await request.json()
    visible_person_ids = {
        person.id
        for person in repository.bill_persons_visible_to_user(int(tg_user["id"]))
    }
    ids = _resolve_bill_participants(
        repository,
        caller,
        data.get("participants"),
        visible_person_ids,
    )
    removed = set(bill.participants) - set(ids)
    if removed:
        settled = _bill_settled_pairs(repository, bill)
        blocked = removed & _locked_people(bill, settled)
        if blocked:
            names = ", ".join(
                (repository.get_bill_person(pid).display_name if repository.get_bill_person(pid) else "?")
                for pid in blocked
            )
            return web.json_response(
                {"error": f"нельзя убрать из счёта — по их позициям уже прошла оплата: {names}"},
                status=409,
            )
        for tx in bill.transactions:
            if tx.creditor in removed:
                tx.creditor = UNKNOWN_PERSON_ID
            for asg in tx.assignments:
                asg.debtors = [d for d in asg.debtors if d not in removed]
            tx.incomplete = any(not a.debtors for a in tx.assignments)
    bill.participants = ids
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_close(request: web.Request):
    from steward.features.bills.payments import settle_debt_offsets

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "close")
    if not ok:
        return web.json_response({"error": err}, status=403)
    settle_debt_offsets(repository, bill_id=bill.id)
    bill.closed = True
    bill.closed_at = datetime.datetime.now()
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_reopen(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "close")
    if not ok:
        return web.json_response({"error": err}, status=403)
    bill.closed = False
    bill.closed_at = None
    repository.restore_bill_people(bill)
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_delete(request: web.Request):
    """DELETE /api/bills/{id} — удалить счёт целиком (до подтверждения).

    Только автор/админ. Разрешено пока счёт не финализирован — чтобы можно было
    отменить ошибочно созданный/собранный счёт. Финальные счета не удаляем
    (участвуют в долговых сводках); их закрывают через /close.
    """
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "close")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if getattr(bill, "distribution_status", "final") == "final":
        return web.json_response({"error": "финальный счёт нельзя удалить — закрой его"}, status=409)
    repository.db.bills_v2 = [b for b in repository.db.bills_v2 if b.id != bill_id]
    await repository.save()
    return web.json_response({"ok": True})


async def handle_bills_tx_add(request: web.Request):
    import uuid as _uuid

    from steward.data.models.bill_v2 import UNKNOWN_PERSON_ID, BillTransaction
    from steward.helpers.bills_validation import (
        is_distribution_incomplete,
        parse_assignment_list,
        validate_transaction_values,
    )
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)

    data = await request.json()
    if not isinstance(data, dict):
        return web.json_response({"error": "тело запроса должно быть объектом"}, status=400)
    label = f"позиция «{data.get('item_name') or 'без названия'}»"
    assignments, error = parse_assignment_list(data.get("assignments", []), label=label)
    if error:
        return web.json_response({"error": error}, status=400)
    quantity = data.get("quantity", sum(a.unit_count for a in assignments) or 1)
    unit_price_minor = data.get("unit_price_minor", 0)
    error = validate_transaction_values(
        unit_price_minor,
        quantity,
        assignments,
        label=label,
    )
    if error:
        return web.json_response({"error": error}, status=400)

    quantity = int(quantity)
    unit_price_minor = int(unit_price_minor)
    incomplete = is_distribution_incomplete(assignments, quantity)
    tx = BillTransaction(
        id=str(_uuid.uuid4()),
        item_name=data.get("item_name", ""),
        creditor=data.get("creditor") or UNKNOWN_PERSON_ID,
        unit_price_minor=unit_price_minor,
        quantity=quantity,
        assignments=assignments,
        source=data.get("source", "manual"),
        incomplete=incomplete,
    )
    bill.transactions.append(tx)
    # Add new participants from assignments
    for asg in assignments:
        for d in asg.debtors:
            if d and d != UNKNOWN_PERSON_ID and d not in bill.participants:
                bill.participants.append(d)
    if tx.creditor and tx.creditor != UNKNOWN_PERSON_ID and tx.creditor not in bill.participants:
        bill.participants.append(tx.creditor)
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    settled = _bill_settled_pairs(repository, bill)
    return web.json_response(_serialize_transaction(tx, _tx_payment_locked(tx, settled)))


async def handle_bills_tx_update(request: web.Request):
    from steward.helpers.bills_validation import (
        is_distribution_incomplete,
        parse_assignment_list,
        validate_transaction_values,
    )
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    tx_id = request.match_info["tid"]
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)

    tx = next((t for t in bill.transactions if t.id == tx_id), None)
    if not tx:
        return web.json_response({"error": "tx not found"}, status=404)

    settled = _bill_settled_pairs(repository, bill)
    if _tx_payment_locked(tx, settled):
        return web.json_response(
            {"error": "по этой позиции уже прошла оплата — правка заблокирована"}, status=409
        )

    data = await request.json()
    if not isinstance(data, dict):
        return web.json_response({"error": "тело запроса должно быть объектом"}, status=400)
    label = f"позиция «{tx.item_name or tx.id}»"
    item_name = data.get("item_name", tx.item_name)
    unit_price_minor = data.get("unit_price_minor", tx.unit_price_minor)
    quantity = data.get("quantity", tx.quantity)
    assignments = tx.assignments
    if "assignments" in data:
        assignments, error = parse_assignment_list(data["assignments"], label=label)
        if error:
            return web.json_response({"error": error}, status=400)
    error = validate_transaction_values(
        unit_price_minor,
        quantity,
        assignments,
        label=label,
    )
    if error:
        return web.json_response({"error": error}, status=400)

    tx.item_name = item_name
    tx.unit_price_minor = int(unit_price_minor)
    tx.quantity = int(quantity)
    tx.assignments = assignments
    tx.incomplete = is_distribution_incomplete(assignments, int(quantity))
    if "creditor" in data:
        tx.creditor = data["creditor"]
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    settled = _bill_settled_pairs(repository, bill)
    return web.json_response(_serialize_transaction(tx, _tx_payment_locked(tx, settled)))


async def handle_bills_tx_delete(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    tx_id = request.match_info["tid"]
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    tx = next((t for t in bill.transactions if t.id == tx_id), None)
    if tx is not None and _tx_payment_locked(tx, _bill_settled_pairs(repository, bill)):
        return web.json_response(
            {"error": "по этой позиции уже прошла оплата — удаление заблокировано"}, status=409
        )
    bill.transactions = [t for t in bill.transactions if t.id != tx_id]
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response({"ok": True})


async def handle_bills_distribute(request: web.Request):
    """Bulk-save the per-item distribution from the web board.

    Body: {"transactions": [{"id": tx_id, "assignments": [{unit_count, debtors}]}]}.
    Updates only the assignments of listed transactions, recomputes `incomplete`,
    adds any new debtors to participants, and moves the bill into `distributing`
    (unless already `final`). Atomic single round-trip for auto-save on drag.
    """
    from steward.data.models.bill_v2 import UNKNOWN_PERSON_ID
    from steward.helpers.bills_validation import (
        is_distribution_incomplete,
        parse_assignment_list,
        validate_transaction_values,
    )
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)

    data = await request.json()
    if not isinstance(data, dict):
        return web.json_response({"error": "тело запроса должно быть объектом"}, status=400)
    entries = data.get("transactions", [])
    if not isinstance(entries, list):
        return web.json_response({"error": "распределение: transactions должны быть списком"}, status=400)
    by_id = {t.id: t for t in bill.transactions}
    settled = _bill_settled_pairs(repository, bill)
    prepared = []
    seen_ids = set()
    for entry in entries:
        if not isinstance(entry, dict):
            return web.json_response({"error": "распределение: элемент transactions должен быть объектом"}, status=400)
        tx = by_id.get(entry.get("id"))
        if not tx:
            continue
        if tx.id in seen_ids:
            return web.json_response(
                {"error": f"позиция «{tx.item_name or tx.id}»: передана несколько раз"},
                status=400,
            )
        seen_ids.add(tx.id)
        # Позиции с уже прошедшей оплатой не перераспределяем.
        if _tx_payment_locked(tx, settled):
            continue
        label = f"позиция «{tx.item_name or tx.id}»"
        assignments, error = parse_assignment_list(
            entry.get("assignments", []),
            label=label,
        )
        if error:
            return web.json_response({"error": error}, status=400)
        error = validate_transaction_values(
            tx.unit_price_minor,
            tx.quantity,
            assignments,
            label=label,
        )
        if error:
            return web.json_response({"error": error}, status=400)
        prepared.append((tx, assignments))

    for tx, assignments in prepared:
        tx.assignments = assignments
        tx.incomplete = is_distribution_incomplete(assignments, tx.quantity)
        for asg in tx.assignments:
            for d in asg.debtors:
                if d and d != UNKNOWN_PERSON_ID and d not in bill.participants:
                    bill.participants.append(d)

    if getattr(bill, "distribution_status", "final") != "final":
        bill.distribution_status = "distributing"
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_finalize(request: web.Request):
    """Confirm distribution: mark the bill `final` so its debts count in summaries."""
    from steward.helpers.bills_validation import (
        is_distribution_incomplete,
        validate_transaction,
    )

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    for index, tx in enumerate(bill.transactions, 1):
        label = f"позиция «{tx.item_name or index}»"
        error = validate_transaction(tx, label=label)
        if error:
            return web.json_response({"error": error}, status=400)
        tx.incomplete = is_distribution_incomplete(tx.assignments, tx.quantity)
    bill.distribution_status = "final"
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_redistribute(request: web.Request):
    """Re-open a finalized bill on the board: move it back to `distributing`.

    Оплаченные позиции при этом не страдают — пер-позиционная блокировка не даёт
    их переназначить ни на доске, ни через `distribute`/`set_creditor`.
    """
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    if bill.closed:
        return web.json_response({"error": "bill closed"}, status=400)
    bill.distribution_status = "distributing"
    bill.updated_at = datetime.datetime.now()
    await repository.save()
    return web.json_response(_serialize_bill_v2(bill, repository.db.bill_payments_v2))


async def handle_bills_suggestions_list(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill:
        return web.json_response({"error": "not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "view")
    if not ok:
        return web.json_response({"error": err}, status=403)
    suggestions = repository.get_pending_suggestions_for_bill(bill_id)
    return web.json_response([_serialize_suggestion(s) for s in suggestions])


async def handle_bills_suggestion_create(request: web.Request):
    import uuid as _uuid

    from steward.data.models.bill_v2 import (
        UNKNOWN_PERSON_ID,
        BillItemAssignment,
        BillItemSuggestion,
        BillTransaction,
    )
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    bill_id = int(request.match_info["id"])
    bill = repository.get_bill_v2(bill_id)
    if not bill or bill.closed:
        return web.json_response({"error": "not found or closed"}, status=404)

    proposer, _ = repository.get_or_create_bill_person(
        telegram_id=int(tg_user["id"]),
        display_name=tg_user.get("first_name") or tg_user.get("username") or str(tg_user["id"]),
        username=tg_user.get("username"),
    )

    data = await request.json()
    proposed_tx = []
    for raw in data.get("transactions", []):
        assignments = [
            BillItemAssignment(unit_count=int(a.get("unit_count", 1)), debtors=list(a.get("debtors", [])))
            for a in raw.get("assignments", [])
        ]
        proposed_tx.append(BillTransaction(
            id=str(_uuid.uuid4()),
            item_name=raw.get("item_name", ""),
            creditor=raw.get("creditor") or UNKNOWN_PERSON_ID,
            unit_price_minor=int(raw.get("unit_price_minor", 0)),
            quantity=int(raw.get("quantity", 1)),
            assignments=assignments,
            source=raw.get("source", "manual"),
            incomplete=any(not a.debtors for a in assignments),
        ))

    suggestion = BillItemSuggestion(
        id=str(_uuid.uuid4()),
        bill_id=bill.id,
        proposed_by_person_id=proposer.id,
        proposed_tx=proposed_tx,
        bill_updated_at_propose=bill.updated_at,
    )
    repository.db.bill_item_suggestions.append(suggestion)

    from steward.delayed_action.bill_suggestion_lifecycle import (
        schedule_suggestion_lifecycle,
    )
    schedule_suggestion_lifecycle(repository, suggestion.id)

    await repository.save()
    return web.json_response(_serialize_suggestion(suggestion))


async def handle_bills_suggestion_approve(request: web.Request):
    import uuid as _uuid
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    sid = request.match_info["sid"]
    suggestion = repository.get_bill_suggestion(sid)
    from steward.data.models.bill_v2 import SuggestionStatus
    if not suggestion or suggestion.status != SuggestionStatus.PENDING:
        return web.json_response({"error": "not found or already decided"}, status=404)
    bill = repository.get_bill_v2(suggestion.bill_id)
    if not bill:
        return web.json_response({"error": "bill not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)

    if suggestion.bill_updated_at_propose and bill.updated_at != suggestion.bill_updated_at_propose:
        return web.json_response({"error": "bill changed since proposal"}, status=409)

    for tx in suggestion.proposed_tx:
        tx.id = str(_uuid.uuid4())
        tx.added_by_person_id = suggestion.proposed_by_person_id
        bill.transactions.append(tx)
    if suggestion.proposed_by_person_id not in bill.participants:
        bill.participants.append(suggestion.proposed_by_person_id)
    bill.updated_at = datetime.datetime.now()
    suggestion.status = SuggestionStatus.APPROVED
    suggestion.decided_at = datetime.datetime.now()
    person = repository.get_bill_person_by_telegram_id(int(tg_user["id"]))
    suggestion.decided_by_person_id = person.id if person else None
    await repository.save()
    return web.json_response(_serialize_suggestion(suggestion))


async def handle_bills_suggestion_reject(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    sid = request.match_info["sid"]
    suggestion = repository.get_bill_suggestion(sid)
    from steward.data.models.bill_v2 import SuggestionStatus
    if not suggestion or suggestion.status != SuggestionStatus.PENDING:
        return web.json_response({"error": "not found or already decided"}, status=404)
    bill = repository.get_bill_v2(suggestion.bill_id)
    if not bill:
        return web.json_response({"error": "bill not found"}, status=404)
    ok, err = _check_bill_access(bill, int(tg_user["id"]), repository, "edit")
    if not ok:
        return web.json_response({"error": err}, status=403)
    suggestion.status = SuggestionStatus.REJECTED
    suggestion.decided_at = datetime.datetime.now()
    person = repository.get_bill_person_by_telegram_id(int(tg_user["id"]))
    suggestion.decided_by_person_id = person.id if person else None
    await repository.save()
    return web.json_response(_serialize_suggestion(suggestion))


async def handle_bills_payment_details_get(request: web.Request):
    from steward.features.bills.payments import find_debt_bill_ids

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)

    caller = repository.get_bill_person_by_telegram_id(int(tg_user["id"]))
    target_id = request.match_info.get("person_id")
    if target_id is None:
        if caller is None:
            return web.json_response({"person_id": None, "payment_details": ""})

        return web.json_response(_payment_details_payload(caller))

    target = repository.get_bill_person(target_id)
    if target is None:
        return web.json_response({"error": "person not found"}, status=404)

    if caller is None:
        return web.json_response({"error": "no access"}, status=403)

    if caller.id != target.id:
        currencies = {bill.currency for bill in repository.db.bills_v2}
        can_pay = any(
            find_debt_bill_ids(
                repository,
                caller.id,
                target.id,
                currency,
            )
            for currency in currencies
        )
        if not can_pay:
            return web.json_response({"error": "no access"}, status=403)

    return web.json_response(_payment_details_payload(target))


async def handle_bills_payment_details_update(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)

    data = await request.json()
    payment_details = data.get("payment_details")
    if not isinstance(payment_details, str):
        return web.json_response({"error": "invalid payment details"}, status=400)

    payment_details = payment_details.strip()
    if len(payment_details) > 2000:
        return web.json_response({"error": "payment details are too long"}, status=400)

    person = _request_bill_person(repository, tg_user)
    person.description = payment_details
    await repository.save()
    return web.json_response(_payment_details_payload(person))


async def handle_bills_payment_create(request: web.Request):
    from steward.features.bills.payments import (
        find_debt_bill_ids,
        register_outgoing_payment,
    )

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)

    data = await request.json()
    amount_minor = _positive_payment_amount(data)
    currency = _payment_currency(data)
    if amount_minor is None or currency is None:
        return web.json_response({"error": "invalid payment"}, status=400)

    debtor = _request_bill_person(repository, tg_user)
    creditor = repository.get_bill_person(str(data.get("creditor") or ""))
    if creditor is None or creditor.id == debtor.id:
        return web.json_response({"error": "invalid creditor"}, status=400)

    bill_ids = find_debt_bill_ids(
        repository,
        debtor.id,
        creditor.id,
        currency,
    )
    if not bill_ids:
        return web.json_response({"error": "no current debt"}, status=409)

    scoped_bill_ids = _payment_bill_ids(data, bill_ids)
    if not scoped_bill_ids:
        return web.json_response({"error": "invalid bill scope"}, status=400)

    payment, settlement = await register_outgoing_payment(
        request.app.get("bot"),
        repository,
        debtor,
        creditor,
        amount_minor,
        currency,
        None,
        scoped_bill_ids,
    )
    return web.json_response(_serialize_payment_result(payment, settlement))


async def handle_bills_payment_received(request: web.Request):
    from steward.features.bills.payments import (
        find_debt_bill_ids,
        register_received_payment,
    )

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)

    data = await request.json()
    amount_minor = _positive_payment_amount(data)
    currency = _payment_currency(data)
    if amount_minor is None or currency is None:
        return web.json_response({"error": "invalid payment"}, status=400)

    creditor = _request_bill_person(repository, tg_user)
    debtor = repository.get_bill_person(str(data.get("debtor") or ""))
    if debtor is None or debtor.id == creditor.id:
        return web.json_response({"error": "invalid debtor"}, status=400)

    bill_ids = find_debt_bill_ids(
        repository,
        debtor.id,
        creditor.id,
        currency,
    )
    if not bill_ids:
        return web.json_response({"error": "no current debt"}, status=409)

    scoped_bill_ids = _payment_bill_ids(data, bill_ids)
    if not scoped_bill_ids:
        return web.json_response({"error": "invalid bill scope"}, status=400)

    payment, settlement = await register_received_payment(
        request.app.get("bot"),
        repository,
        creditor,
        debtor,
        amount_minor,
        currency,
        None,
        scoped_bill_ids,
    )
    return web.json_response(_serialize_payment_result(payment, settlement))


async def handle_bills_credit_write_off(request: web.Request):
    import uuid as _uuid

    from steward.data.models.bill_v2 import BillPaymentV2, PaymentStatus
    from steward.helpers.bills_money import compute_bill_balances

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)

    data = await request.json()
    debtor_id = str(data.get("debtor") or "")
    creditor_id = str(data.get("creditor") or "")
    currency = str(data.get("currency") or "BYN")
    try:
        amount_minor = int(data.get("amount_minor", 0))
    except (TypeError, ValueError):
        return web.json_response({"error": "invalid amount"}, status=400)

    debtor = repository.get_bill_person(debtor_id)
    creditor = repository.get_bill_person(creditor_id)
    if not debtor or not creditor or debtor.id == creditor.id:
        return web.json_response({"error": "invalid credit pair"}, status=400)

    caller = repository.get_bill_person_by_telegram_id(int(tg_user["id"]))
    is_admin = repository.is_admin(int(tg_user["id"]))
    if not is_admin and (not caller or caller.id not in (debtor.id, creditor.id)):
        return web.json_response({"error": "no access to this credit"}, status=403)

    _, credits = compute_bill_balances(
        repository.db.bills_v2,
        repository.db.bill_payments_v2,
    )
    available = credits.get((debtor.id, creditor.id, currency), 0)
    if amount_minor <= 0:
        return web.json_response({"error": "amount must be positive"}, status=400)
    if amount_minor > available:
        return web.json_response({
            "error": "amount exceeds current credit",
            "available_minor": available,
        }, status=409)

    settled_at = datetime.datetime.now()
    payment = BillPaymentV2(
        id=str(_uuid.uuid4()),
        debtor=debtor.id,
        creditor=creditor.id,
        amount_minor=amount_minor,
        currency=currency,
        status=PaymentStatus.CONFIRMED,
        created_at=settled_at,
        settled_at=settled_at,
        bill_ids=[],
        is_refund=True,
    )
    repository.db.bill_payments_v2.append(payment)
    await repository.save()
    return web.json_response({
        "payment": _serialize_payment_v2(payment),
        "written_off_minor": amount_minor,
        "remaining_credit_minor": available - amount_minor,
    })


async def handle_bills_payment_confirm(request: web.Request):
    from steward.data.models.bill_v2 import PaymentStatus
    from steward.features.bills.payments import (
        notify_payment_confirmed,
        settle_payment,
    )

    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)

    pid = request.match_info["pid"]
    payment = repository.get_bill_payment_v2(pid)
    if not payment or payment.status != PaymentStatus.PENDING:
        return web.json_response({"error": "not found or already decided"}, status=404)

    creditor = repository.get_bill_person(payment.creditor)
    is_admin = repository.is_admin(int(tg_user["id"]))
    if not is_admin and (not creditor or creditor.telegram_id != int(tg_user["id"])):
        return web.json_response({"error": "only creditor can confirm"}, status=403)

    payment.status = PaymentStatus.CONFIRMED
    payment.settled_at = datetime.datetime.now()
    settlement = settle_payment(repository, payment)
    if creditor is not None:
        await notify_payment_confirmed(
            request.app.get("bot"),
            repository,
            payment,
            creditor,
            settlement,
        )

    await repository.save()
    return web.json_response(_serialize_payment_result(payment, settlement))


async def handle_bills_payment_reject(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    pid = request.match_info["pid"]
    payment = repository.get_bill_payment_v2(pid)
    from steward.data.models.bill_v2 import PaymentStatus
    if not payment or payment.status != PaymentStatus.PENDING:
        return web.json_response({"error": "not found or already decided"}, status=404)

    creditor = repository.get_bill_person(payment.creditor)
    is_admin = repository.is_admin(int(tg_user["id"]))
    if not is_admin and (not creditor or creditor.telegram_id != int(tg_user["id"])):
        return web.json_response({"error": "only creditor can reject"}, status=403)

    payment.status = PaymentStatus.REJECTED
    await repository.save()
    return web.json_response(_serialize_payment_v2(payment))


async def handle_bills_persons(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    await _ensure_visible_bill_people(repository, int(tg_user["id"]))
    people = repository.bill_persons_visible_to_user(int(tg_user["id"]), include_deleted=True)
    return web.json_response([_serialize_bill_person(person, repository, int(tg_user["id"])) for person in people])


async def handle_bills_person_delete(request: web.Request):
    repository: Repository = request.app["repository"]
    tg_user = _get_tg_user_from_request(request)
    if not tg_user:
        return web.json_response({"error": "auth required"}, status=401)
    person = repository.get_bill_person(request.match_info["person_id"])
    if person is None:
        return web.json_response({"error": "not found"}, status=404)
    user_id = int(tg_user["id"])
    if person.created_by_telegram_id != user_id:
        return web.json_response({"error": "Удалить можно только созданного тобой участника"}, status=403)
    error = _bill_person_delete_error(repository, person, user_id)
    if error:
        return web.json_response({"error": error}, status=409)
    person.deleted_at = person.deleted_at or datetime.datetime.now()
    await repository.save()
    return web.json_response({"deleted": True, "id": person.id})


async def handle_bills_diff_get(request: web.Request):
    repository: Repository = request.app["repository"]
    token = request.match_info["token"]
    snapshot = repository.get_bill_diff_snapshot(token)
    if not snapshot:
        return web.json_response({"error": "not found or expired"}, status=404)
    return web.json_response({
        "token": snapshot.token,
        "bill_id": snapshot.bill_id,
        "before": snapshot.before,
        "after": snapshot.after,
        "created_at": snapshot.created_at.isoformat() if snapshot.created_at else None,
    })


def register_routes(app):
    app.router.add_get("/api/bills", handle_bills_list)
    app.router.add_post("/api/bills", handle_bills_create)
    app.router.add_get("/api/bills/persons", handle_bills_persons)
    app.router.add_delete("/api/bills/persons/{person_id}", handle_bills_person_delete)
    app.router.add_get("/api/bills/history", handle_bills_history)
    app.router.add_get("/api/bills/circle", handle_bills_circle)
    app.router.add_get("/api/bills/diff/{token}", handle_bills_diff_get)
    app.router.add_get("/api/bills/payment-details", handle_bills_payment_details_get)
    app.router.add_put("/api/bills/payment-details", handle_bills_payment_details_update)
    app.router.add_get(
        "/api/bills/payment-details/{person_id}",
        handle_bills_payment_details_get,
    )
    app.router.add_post("/api/bills/payments", handle_bills_payment_create)
    app.router.add_post("/api/bills/payments/received", handle_bills_payment_received)
    app.router.add_post("/api/bills/credits/write-off", handle_bills_credit_write_off)
    app.router.add_put("/api/bills/payments/{pid}/confirm", handle_bills_payment_confirm)
    app.router.add_put("/api/bills/payments/{pid}/reject", handle_bills_payment_reject)
    app.router.add_post("/api/bills/suggestions/{sid}/approve", handle_bills_suggestion_approve)
    app.router.add_post("/api/bills/suggestions/{sid}/reject", handle_bills_suggestion_reject)
    app.router.add_post("/api/bills/resolve-people", handle_bills_resolve_people)
    app.router.add_get("/api/bills/{id}", handle_bills_get)
    app.router.add_get("/api/bills/{id}/activity", handle_bill_activity)
    app.router.add_delete("/api/bills/{id}", handle_bills_delete)
    app.router.add_put("/api/bills/{id}/close", handle_bills_close)
    app.router.add_put("/api/bills/{id}/reopen", handle_bills_reopen)
    app.router.add_post("/api/bills/{id}/transactions", handle_bills_tx_add)
    app.router.add_patch("/api/bills/{id}/transactions/{tid}", handle_bills_tx_update)
    app.router.add_delete("/api/bills/{id}/transactions/{tid}", handle_bills_tx_delete)
    app.router.add_post("/api/bills/{id}/collect", handle_bills_collect)
    app.router.add_delete("/api/bills/{id}/collect/{index}", handle_bills_collect_delete)
    app.router.add_patch("/api/bills/{id}/collect/{index}", handle_bills_collect_edit)
    app.router.add_post("/api/bills/{id}/parse", handle_bills_parse)
    app.router.add_post("/api/bills/{id}/share-image", handle_bills_share_image)
    app.router.add_put("/api/bills/{id}/creditor", handle_bills_set_creditor)
    app.router.add_put("/api/bills/{id}/participants", handle_bills_set_participants)
    app.router.add_put("/api/bills/{id}/distribution", handle_bills_distribute)
    app.router.add_put("/api/bills/{id}/finalize", handle_bills_finalize)
    app.router.add_put("/api/bills/{id}/redistribute", handle_bills_redistribute)
    app.router.add_get("/api/bills/{id}/suggestions", handle_bills_suggestions_list)
    app.router.add_post("/api/bills/{id}/suggestions", handle_bills_suggestion_create)
