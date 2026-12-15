"""
Ports — what the use cases need from the outside world, declared on the inside.

The use cases (backend/jobs.py, backend/services.py) must store jobs and
experiments and know the time, but must not depend on the database or the
system clock: the dependency rule points inwards.  So they depend on the
interfaces here, and the adapters in database/ implement them.  backend/api.py
and backend/deps.py, the outermost code, choose the implementations and pass
them in.

The interfaces are typing.Protocol classes: an adapter matches by having the
methods, without importing or inheriting anything from here.  Tests pass
in-memory fakes the same way.
"""

from datetime import datetime, timezone
from typing import Callable, ContextManager, Optional, Protocol

# Job states.  The use case decides what they mean; the queue only stores them.
QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED = "queued", "running", "succeeded", "failed", "cancelled"
ACTIVE = (QUEUED, RUNNING)
FINISHED = (SUCCEEDED, FAILED, CANCELLED)

# The current time, timezone-aware UTC
Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class JobQueue(Protocol):
    """Where a worker takes jobs from and reports them back (database.jobs.SqlJobQueue)."""

    def claim_next_job(self, worker_id: str) -> Optional[dict]:
        """Take the oldest queued job for this worker, or None."""

    def heartbeat(self, job_id: int, worker_id: str, progress: float) -> str:
        """Record progress; returns "continue", "cancel" or "lost"."""

    def finish_job(self, job_id: int, worker_id: str, status: str, result: Optional[dict] = None,
                   error: Optional[str] = None, provenance: Optional[dict] = None) -> bool:
        """End a running job; False if it was no longer this worker's."""

    def release_job(self, job_id: int, worker_id: str) -> bool:
        """Put a running job back in the queue, not counting the attempt."""

    def get_job(self, job_id: int) -> Optional[dict]:
        """The job as it stands, or None."""

    def delete_finished_jobs(self, finished_before: datetime) -> int:
        """Delete jobs finished before a time; returns how many."""


class ExperimentStore(Protocol):
    """Where experiments, XP and challenge records are kept (database.models.SqlExperimentStore)."""

    def transaction(self) -> ContextManager["ExperimentStore"]:
        """A store whose writes are all kept, or all undone if the block raises.

        A use case that writes more than once (a challenge run) does its writes
        through it, so a failure halfway leaves nothing behind.
        """

    def save_experiment(self, data: dict) -> int:
        """Store an experiment; returns its id."""

    def get_experiment(self, experiment_id: int) -> Optional[dict]:
        """The experiment, or None."""

    def count_user_experiments_since(self, user_id: int, since_iso: str) -> int:
        """How many experiments the user has run since a UTC ISO-8601 time."""

    def add_user_xp(self, user_id: int, xp_gain: int) -> dict:
        """Award XP; returns the user's new xp, level and rank."""

    def lock_user(self, user_id: int) -> None:
        """Inside a transaction: make other transactions for this user wait until it ends."""

    def get_user(self, user_id: int) -> Optional[dict]:
        """The user's public profile (id, username, xp, level, rank), or None."""

    def get_best_challenge_grade(self, user_id: int, challenge_id: str) -> Optional[str]:
        """The best grade (S > A > B > C) the user has reached on a challenge, or None."""

    def save_challenge_record(self, data: dict) -> int:
        """Store one challenge attempt; returns its id."""
