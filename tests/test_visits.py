"""The lobby's visit counter: a count per day, and one count per address per interval."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.api import app
from backend.routers import visits
from database.models import count_visits, get_connection, record_visit


@pytest.fixture
def client(db_backend, monkeypatch):
    monkeypatch.setattr("database.models.DB_PATH", db_backend)
    monkeypatch.setattr(visits, "_last_counted", {})
    with TestClient(app) as c:
        yield c


def test_no_visits_yet_counts_zero(db_backend):
    assert count_visits(db_backend) == 0


def test_visits_add_up_across_days(db_backend):
    day1 = datetime(2026, 12, 26, 23, 0, tzinfo=timezone.utc)
    day2 = datetime(2026, 12, 27, 1, 0, tzinfo=timezone.utc)
    assert record_visit(day1, db_backend) == 1
    assert record_visit(day1, db_backend) == 2
    assert record_visit(day2, db_backend) == 3
    assert count_visits(db_backend) == 3

    conn = get_connection(db_backend)
    rows = conn.execute("SELECT day, visits FROM site_visits ORDER BY day").fetchall()
    conn.close()
    # One row per day, and nothing about who visited
    assert [(r["day"], r["visits"]) for r in rows] == [("2026-12-26", 2), ("2026-12-27", 1)]


def test_one_address_is_counted_once_per_interval(client):
    assert client.post("/api/visits").json() == {"total": 1}
    assert client.post("/api/visits").json() == {"total": 1}
    other = {"CF-Connecting-IP": "203.0.113.7"}
    assert client.post("/api/visits", headers=other).json() == {"total": 2}
    assert client.get("/api/visits").json() == {"total": 2}


def test_an_address_counts_again_once_its_interval_has_passed():
    visits._last_counted.clear()
    assert visits._may_count("198.51.100.1", 1000.0)
    assert not visits._may_count("198.51.100.1", 1000.0 + visits.VISIT_INTERVAL - 1)
    assert visits._may_count("198.51.100.1", 1000.0 + visits.VISIT_INTERVAL)
    # ...and the addresses whose interval passed are forgotten
    assert list(visits._last_counted) == ["198.51.100.1"]
    visits._last_counted.clear()


def test_reading_the_count_does_not_count(client):
    client.get("/api/visits")
    client.get("/api/visits")
    assert client.get("/api/visits").json() == {"total": 0}
