"""Round-trip the current on-disk database and upgrade a supported legacy snapshot."""
import json

from steward.data.models.db import Database
from steward.data.models.user import User
from steward.data.repository import Repository
from steward.data.split_storage import SplitJsonStorage


async def test_user_round_trip(tmp_path):
    repo = Repository(SplitJsonStorage(tmp_path))
    await repo.migrate()
    repo.db.users.append(User(42, username="test", chat_ids=[-100]))
    await repo.save()

    reopened = Repository(SplitJsonStorage(tmp_path))
    await reopened.migrate()
    assert reopened.db.users == repo.db.users
    assert reopened.db.version == repo.db.version


async def test_legacy_admin_ids_survive_migration_and_restart(tmp_path):
    source = tmp_path / "legacy.json"
    source.write_text(json.dumps({"version": 45, "admin_ids": [123, 456]}))
    directory = tmp_path / "database"
    repo = Repository(SplitJsonStorage(directory, legacy=source))
    await repo.migrate()
    assert repo.db.version == Database().version
    assert repo.is_admin(123) and repo.is_admin(456)
    assert not repo.is_admin(42)
    reopened = Repository(SplitJsonStorage(directory))
    await reopened.migrate()
    assert reopened.db.admin_ids == repo.db.admin_ids
