"""Visits to the site: the counter in the lobby.

Only a count per day is stored, nothing about who visited.  The lobby asks
to be counted once a day per browser (it remembers the day in localStorage);
here, one address is counted at most once per VISIT_INTERVAL, so reloading
or a script posting in a loop cannot run the number up quickly.
"""

import threading
import time

from fastapi import APIRouter, Request

from backend.routers.auth import client_ip
from database.models import count_visits, record_visit

router = APIRouter(prefix="/api/visits", tags=["visits"])

VISIT_INTERVAL = 10 * 60  # seconds

# address -> when it was last counted (time.monotonic).  In memory only: a
# restart forgets it, which at worst counts someone twice.
_last_counted: dict[str, float] = {}
_lock = threading.Lock()


def _may_count(address: str, now: float) -> bool:
    with _lock:
        # Drop the addresses whose interval has passed, so the dict stays small
        for old in [a for a, t in _last_counted.items() if now - t >= VISIT_INTERVAL]:
            del _last_counted[old]
        if address in _last_counted:
            return False
        _last_counted[address] = now
        return True


@router.get("")
def get_visits():
    """Visits so far, without counting this request."""
    return {"total": count_visits()}


@router.post("")
def post_visit(request: Request):
    """Count a visit, unless this address was counted in the last VISIT_INTERVAL; return the total."""
    if _may_count(client_ip(request), time.monotonic()):
        return {"total": record_visit()}
    return {"total": count_visits()}
