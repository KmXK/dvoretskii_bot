"""Room codes and inactivity policy. Each game owns its membership and rules."""
import secrets

IDLE = 12 * 60 * 60
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_code(rooms):
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
        if code not in rooms:
            return code


def expired_codes(rooms, now):
    return [code for code, room in rooms.items() if now - room.touched >= IDLE]


def expire_seated_rooms(rooms, members, now):
    """For lobbies indexed by user -> (code, seat). Drop a whole room atomically."""
    expired = expired_codes(rooms, now)
    if expired:
        for code in expired:
            del rooms[code]
        for uid, (code, _) in list(members.items()):
            if code not in rooms:
                del members[uid]
