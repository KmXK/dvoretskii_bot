"""Votes, status history and editing permissions for feature requests."""
from time import time

from steward.data.models.feature_request import FeatureRequest, FeatureRequestChange, FeatureRequestStatus
from steward.data.repository import Repository


STATUS_LABELS = {
    FeatureRequestStatus.OPEN: "Открыт",
    FeatureRequestStatus.DONE: "Завершён",
    FeatureRequestStatus.DENIED: "Отклонён",
    FeatureRequestStatus.IN_PROGRESS: "В работе",
    FeatureRequestStatus.TESTING: "На тестировании",
}


def can_edit(repo: Repository, fr: FeatureRequest, user_id: int, permission: str) -> bool:
    return fr.author_id == user_id or repo.has_permission(user_id, permission)


def set_vote(fr: FeatureRequest, user_id: int, voted: bool) -> bool:
    if fr.votes is None:  # Older snapshots can contain null.
        fr.votes = set()
    if (user_id in fr.votes) == voted:
        return False
    if voted:
        fr.votes.add(user_id)
    else:
        fr.votes.discard(user_id)
    return True


def set_status(fr: FeatureRequest, status: FeatureRequestStatus, user_id: int, message_id: int = 0) -> bool:
    if fr.status == status:
        return False
    fr.history.append(FeatureRequestChange(user_id, time(), message_id, status))
    return True
