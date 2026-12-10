"""
Background jobs — running what database/jobs.py queues.

    JobType      what a kind of job accepts (a pydantic model) and how to run it
    JobContext   handed to the running job: report progress, learn to stop
    run_next_job claim one job, run it to an end state; everything a test needs
    Worker       a thread that calls run_next_job in a loop

The worker runs inside the web process: the free hosting tier has no
separate worker service.  That is why the queue is in the database and why
a job can be interrupted at any moment: see database/jobs.py for how a job
survives its worker.  This module does not import that queue: it works with
any backend.ports.JobQueue, and backend/api.py hands it the database one.

A handler is `run(params, ctx) -> dict`.  It must call ctx.progress()
regularly (well inside database.jobs.STALE_AFTER): that is its heartbeat,
and the only point at which it can be cancelled or interrupted.
"""

import logging
import os
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable, Optional

from pydantic import BaseModel

from backend import provenance
from backend.ports import CANCELLED, FAILED, SUCCEEDED, Clock, JobQueue, utc_now

log = logging.getLogger("lunalab.jobs")

# Finished jobs are kept this long, then deleted by the worker
RETENTION = timedelta(days=7)
_CLEANUP_EVERY_SECONDS = 3600.0


@dataclass(frozen=True)
class JobType:
    params_model: type[BaseModel]
    run: Callable  # run(params: params_model, ctx: JobContext) -> dict (JSON-serialisable)
    description: str = ""
    # What decides the result, besides the params (see backend/provenance.py):
    # the science module the handler calls into (its imports are followed),
    code: Optional[str] = None
    # constants the handler passes to it,
    settings: dict = field(default_factory=dict)
    # and the handler itself: bump when it changes what it computes or returns.
    revision: int = 1

    def provenance(self) -> Optional[dict]:
        """The record stored with a result, or None for a type that declares no code."""
        if self.code is None:
            return None
        return provenance.describe(self.code, self.settings, self.revision)

    def is_current(self, recorded: Optional[dict]) -> bool:
        """Would this type, as it stands now, produce the result `recorded` describes?"""
        current = self.provenance()
        if current is None:
            return True   # nothing declared, nothing to compare
        return recorded is not None and recorded.get("fingerprint") == current["fingerprint"]


class JobCancelled(Exception):
    """The user cancelled the job."""


class JobInterrupted(Exception):
    """The worker is shutting down; the job goes back to the queue."""


class JobLost(Exception):
    """The job is no longer this worker's (it was presumed dead and requeued)."""


class JobContext:
    def __init__(self, job: dict, worker_id: str, queue: JobQueue,
                 should_stop: Callable[[], bool] = lambda: False,
                 heartbeat_interval: float = 1.0):
        self.job = job
        self._worker_id = worker_id
        self._queue = queue
        self._should_stop = should_stop
        self._interval = heartbeat_interval
        self._last_beat: Optional[float] = None

    def progress(self, fraction: float) -> None:
        """
        Report progress (0-1).  Raises to unwind the handler when the job
        should not continue; handlers let those exceptions propagate.
        """
        if self._should_stop():
            raise JobInterrupted()
        # The database write is rate-limited; cancellation is noticed at the same rate
        now = time.monotonic()
        if self._last_beat is not None and now - self._last_beat < self._interval:
            return
        self._last_beat = now
        outcome = self._queue.heartbeat(self.job["id"], self._worker_id, fraction)
        if outcome == "cancel":
            raise JobCancelled()
        if outcome == "lost":
            raise JobLost()


def _error_message(error: Exception) -> str:
    # ValueError (which includes pydantic's ValidationError) carries a message
    # written for the user; anything else is a bug whose text stays in the log.
    if isinstance(error, ValueError):
        return str(error)[:500]
    return f"Internal error ({type(error).__name__})."


def run_next_job(worker_id: str, job_types: dict[str, JobType], queue: JobQueue,
                 should_stop: Callable[[], bool] = lambda: False,
                 heartbeat_interval: float = 1.0) -> Optional[dict]:
    """
    Claim the oldest queued job and run it until it ends, one way or another.

    Returns the job as it stands afterwards, or None if nothing was queued.
    Never raises because of the job itself.
    """
    job = queue.claim_next_job(worker_id)
    if job is None:
        return None
    job_id = job["id"]
    ctx = JobContext(job, worker_id, queue, should_stop, heartbeat_interval)
    try:
        job_type = job_types.get(job["type"])
        if job_type is None:
            raise ValueError(f"Unknown job type '{job['type']}'.")
        # Validated at submission, but the job may have waited across a deploy
        params = job_type.params_model.model_validate(job["params"])
        result = job_type.run(params, ctx)
        if not queue.finish_job(job_id, worker_id, SUCCEEDED, result=result,
                                provenance=job_type.provenance()):
            log.warning("job %s finished but was no longer ours; result discarded", job_id)
    except JobCancelled:
        queue.finish_job(job_id, worker_id, CANCELLED)
    except JobInterrupted:
        queue.release_job(job_id, worker_id)
    except JobLost:
        log.warning("job %s was taken from this worker; stopping", job_id)
    except Exception as error:
        log.exception("job %s (%s) failed", job_id, job["type"])
        queue.finish_job(job_id, worker_id, FAILED, error=_error_message(error))
    return queue.get_job(job_id)


class Worker:
    """Runs queued jobs on a background thread, one at a time."""

    def __init__(self, job_types: dict[str, JobType], queue: JobQueue,
                 poll_interval: float = 30.0, heartbeat_interval: float = 1.0, clock: Clock = utc_now):
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}-{secrets.token_hex(4)}"
        self._job_types = job_types
        self._queue = queue
        self._clock = clock
        # notify() wakes the worker at once for jobs submitted in this process.
        # Polling only finds stale jobs and other processes' submissions, so it
        # can be slow, which spares the database a connection every few seconds.
        self._poll_interval = poll_interval
        self._heartbeat_interval = heartbeat_interval
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_cleanup: Optional[float] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="lunalab-job-worker", daemon=True)
        self._thread.start()

    def notify(self) -> None:
        """A job was just queued."""
        self._wake.set()

    def stop(self, timeout: float = 10.0) -> None:
        """Stop; a running job goes back to the queue at its next progress report."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                job = run_next_job(self.worker_id, self._job_types, self._queue,
                                   self._stop.is_set, self._heartbeat_interval)
                if job is None:
                    self._cleanup()
            except Exception:
                # The database being unreachable must not kill the worker
                log.exception("job worker: error outside a job; retrying after a pause")
                job = None
            if job is None:
                self._wake.wait(self._poll_interval)
                self._wake.clear()

    def _cleanup(self) -> None:
        now = time.monotonic()
        if self._last_cleanup is not None and now - self._last_cleanup < _CLEANUP_EVERY_SECONDS:
            return
        self._last_cleanup = now
        deleted = self._queue.delete_finished_jobs(self._clock() - RETENTION)
        if deleted:
            log.info("deleted %d finished jobs older than %s", deleted, RETENTION)
