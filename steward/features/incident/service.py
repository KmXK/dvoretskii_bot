"""Access and lifecycle of a chat incident."""
import time

from steward.data.models.incident import INCIDENT_STATUS_OPEN, INCIDENT_STATUS_RESOLVED, Incident


def can_manage(incident: Incident, user_id: int, admins: set[int]) -> bool:
    return incident.author_id == user_id or user_id in admins


def set_status(incident: Incident, status: str, user_id: int) -> bool:
    if status not in (INCIDENT_STATUS_OPEN, INCIDENT_STATUS_RESOLVED):
        raise ValueError("bad status")
    if incident.status == status:
        return False
    incident.status = status
    resolved = status == INCIDENT_STATUS_RESOLVED
    incident.closed_at = time.time() if resolved else None
    incident.closed_by = user_id if resolved else None
    return True
