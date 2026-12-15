"""
Tests for the ports (backend/ports.py): the use cases run on in-memory fakes,
with no database and no real clock, and nothing inside imports outwards.

The fakes are the point.  If the worker or the simulation use case still
reached for the database or the system time on its own, these tests would
either fail or quietly touch a real database.
"""

import ast
import pathlib
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import BaseModel

from backend.jobs import JobType, Worker, run_next_job
from backend.ports import CANCELLED, FAILED, QUEUED, RUNNING, SUCCEEDED
from backend.errors import NotFound
from backend.services import (DAILY_SIMULATION_XP_LIMIT, SIMULATION_XP, SimulationInput, get_owned_experiment,
                              run_challenge, simulate_and_save)
from terrain.lunar_surface import FallbackSurfaceProvider

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# In-memory adapters
# ---------------------------------------------------------------------------

class MemoryJobQueue:
    """backend.ports.JobQueue in a dict."""

    def __init__(self, *jobs: dict):
        self.jobs = {}
        for i, job in enumerate(jobs, start=1):
            self.jobs[i] = {"id": i, "status": QUEUED, "cancel_requested": False, "worker_id": None, **job}
        self.deleted_before = None

    def claim_next_job(self, worker_id):
        for job in self.jobs.values():
            if job["status"] == QUEUED:
                job.update(status=RUNNING, worker_id=worker_id)
                return dict(job)
        return None

    def heartbeat(self, job_id, worker_id, progress):
        job = self.jobs[job_id]
        if job["worker_id"] != worker_id or job["status"] != RUNNING:
            return "lost"
        job["progress"] = progress
        return "cancel" if job["cancel_requested"] else "continue"

    def finish_job(self, job_id, worker_id, status, result=None, error=None, provenance=None):
        job = self.jobs[job_id]
        if job["worker_id"] != worker_id or job["status"] != RUNNING:
            return False
        job.update(status=status, result=result, error=error, provenance=provenance)
        return True

    def release_job(self, job_id, worker_id):
        self.jobs[job_id].update(status=QUEUED, worker_id=None)
        return True

    def get_job(self, job_id):
        return dict(self.jobs[job_id])

    def delete_finished_jobs(self, finished_before):
        self.deleted_before = finished_before
        return 0


class MemoryExperimentStore:
    """backend.ports.ExperimentStore in a list; experiments are stamped with the fake clock."""

    def __init__(self, clock):
        self.clock = clock
        self.experiments = []
        self.xp = {}
        self.challenge_records = []

    def save_experiment(self, data):
        self.experiments.append({**data, "id": len(self.experiments) + 1, "created_at": self.clock()})
        return len(self.experiments)

    def get_experiment(self, experiment_id):
        return next((e for e in self.experiments if e["id"] == experiment_id), None)

    def count_user_experiments_since(self, user_id, since_iso):
        since = datetime.fromisoformat(since_iso)
        return sum(1 for e in self.experiments if e["user_id"] == user_id and e["created_at"] >= since)

    def add_user_xp(self, user_id, xp_gain):
        self.xp[user_id] = self.xp.get(user_id, 0) + xp_gain
        return {"user_id": user_id, "xp": self.xp[user_id]}

    def lock_user(self, user_id):
        pass   # one thread: nothing runs at the same time

    def get_user(self, user_id):
        return {"id": user_id, "xp": self.xp.get(user_id, 0)}

    def get_best_challenge_grade(self, user_id, challenge_id):
        grades = {r["grade"] for r in self.challenge_records
                  if r["user_id"] == user_id and r["challenge_id"] == challenge_id}
        return next((g for g in "SABC" if g in grades), None)

    def save_challenge_record(self, data):
        self.challenge_records.append(data)
        return len(self.challenge_records)

    @contextmanager
    def transaction(self):
        """Like the database: if the block raises, every write in it is undone."""
        saved = (list(self.experiments), dict(self.xp), list(self.challenge_records))
        try:
            yield self
        except BaseException:
            self.experiments, self.xp, self.challenge_records = saved
            raise


class FakeClock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Count(BaseModel):
    n: int = 1


def job_types(handler):
    return {"count": JobType(params_model=Count, run=handler)}


# ---------------------------------------------------------------------------
# The worker on an in-memory queue
# ---------------------------------------------------------------------------

def test_worker_runs_a_job_on_any_queue():
    queue = MemoryJobQueue({"type": "count", "params": {"n": 3}})

    def handler(params, ctx):
        ctx.progress(0.5)
        return {"n": params.n}

    job = run_next_job("w1", job_types(handler), queue, heartbeat_interval=0)
    assert job["status"] == SUCCEEDED and job["result"] == {"n": 3}
    assert run_next_job("w1", job_types(handler), queue) is None   # nothing left


def test_worker_stops_a_cancelled_job_and_records_failures():
    queue = MemoryJobQueue({"type": "count", "params": {}}, {"type": "count", "params": {"n": "x"}})

    def handler(params, ctx):
        queue.jobs[1]["cancel_requested"] = True
        ctx.progress(0.1)
        return {}

    assert run_next_job("w1", job_types(handler), queue, heartbeat_interval=0)["status"] == CANCELLED
    failed = run_next_job("w1", job_types(handler), queue, heartbeat_interval=0)
    assert failed["status"] == FAILED and "n" in failed["error"]


def test_worker_cleanup_uses_its_clock():
    queue = MemoryJobQueue()
    now = datetime(2026, 3, 1, tzinfo=timezone.utc)
    worker = Worker(job_types(lambda params, ctx: {}), queue, clock=FakeClock(now))
    worker._cleanup()
    assert queue.deleted_before == now - timedelta(days=7)


# ---------------------------------------------------------------------------
# The simulation use case on an in-memory store and a fake clock
# ---------------------------------------------------------------------------

REQUEST = SimulationInput(impactor_diameter=5.0, impact_velocity=18_000.0, impact_angle=45.0)
USER = {"id": 7}


def test_simulation_xp_cap_resets_at_utc_midnight():
    clock = FakeClock(datetime(2026, 3, 1, 23, 50, tzinfo=timezone.utc))
    store = MemoryExperimentStore(clock)
    surface = FallbackSurfaceProvider()
    awarded = [simulate_and_save(REQUEST, USER, store, surface, clock).xp_awarded
               for _ in range(DAILY_SIMULATION_XP_LIMIT + 1)]
    assert awarded == [SIMULATION_XP] * DAILY_SIMULATION_XP_LIMIT + [0]

    clock.now = datetime(2026, 3, 2, 0, 0, tzinfo=timezone.utc)   # a new UTC day
    assert simulate_and_save(REQUEST, USER, store, surface, clock).xp_awarded == SIMULATION_XP
    assert store.xp[USER["id"]] == SIMULATION_XP * (DAILY_SIMULATION_XP_LIMIT + 1)


def test_simulation_reads_elevation_from_the_surface_it_is_given():
    class Flat(FallbackSurfaceProvider):
        def get_elevation(self, latitude, longitude):
            return -1234.5

    clock = FakeClock(datetime(2026, 3, 1, tzinfo=timezone.utc))
    store = MemoryExperimentStore(clock)
    req = replace(REQUEST, latitude=10.0, longitude=20.0)
    res = simulate_and_save(req, USER, store, Flat(), clock)
    assert res.impact_location["elevation"] == -1234.5
    assert store.experiments[0]["surface_elevation"] == -1234.5


def test_experiments_of_other_users_are_not_found():
    store = MemoryExperimentStore(FakeClock(datetime(2026, 3, 1, tzinfo=timezone.utc)))
    store.save_experiment({"user_id": 1})
    assert get_owned_experiment(1, {"id": 1}, store)["id"] == 1
    with pytest.raises(NotFound):
        get_owned_experiment(1, {"id": 2}, store)


def test_challenge_run_records_the_attempt_and_its_xp():
    clock = FakeClock(datetime(2026, 3, 1, tzinfo=timezone.utc))
    store = MemoryExperimentStore(clock)
    res = run_challenge("apollo_tranquillity", REQUEST, USER, store, FallbackSurfaceProvider(), clock)
    assert len(store.experiments) == 1 and len(store.challenge_records) == 1
    assert store.challenge_records[0]["experiment_id"] == res["simulation"].experiment_id
    assert res["user"]["xp"] == SIMULATION_XP + res["evaluation"]["xp_gain"]


def test_a_failed_challenge_write_keeps_nothing():
    class FailingRecords(MemoryExperimentStore):
        def save_challenge_record(self, data):
            raise RuntimeError("disk full")

    clock = FakeClock(datetime(2026, 3, 1, tzinfo=timezone.utc))
    store = FailingRecords(clock)
    with pytest.raises(RuntimeError):
        run_challenge("apollo_tranquillity", REQUEST, USER, store, FallbackSurfaceProvider(), clock)
    assert store.experiments == [] and store.xp == {} and store.challenge_records == []


# ---------------------------------------------------------------------------
# The dependency rule, checked on the source
# ---------------------------------------------------------------------------

def imported_packages(path: pathlib.Path) -> set[str]:
    """Top-level packages a module imports, including imports inside functions."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


@pytest.mark.parametrize("path", sorted((ROOT / "simulation").glob("*.py")) + sorted((ROOT / "terrain").glob("*.py")),
                         ids=lambda p: f"{p.parent.name}/{p.name}")
def test_science_imports_nothing_from_the_application(path):
    assert imported_packages(path).isdisjoint({"backend", "database", "fastapi", "starlette", "pydantic"})


@pytest.mark.parametrize("name", ["ports.py", "jobs.py", "services.py"])
def test_use_cases_do_not_import_the_database(name):
    assert "database" not in imported_packages(ROOT / "backend" / name)


def test_services_know_nothing_of_http():
    """Errors are its own (backend/errors.py) and so are its inputs and outputs, not the API's schemas."""
    tree = ast.parse((ROOT / "backend" / "services.py").read_text(encoding="utf-8"))
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    modules |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not {m for m in modules if m.split(".")[0] in ("fastapi", "starlette") or m == "backend.schemas"}
