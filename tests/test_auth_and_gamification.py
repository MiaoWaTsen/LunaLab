"""
Tests for User Authentication and Gamification / Challenge Systems.
"""

import os

import pytest
from fastapi.testclient import TestClient

from backend.api import app
from database.models import (
    get_connection,
    create_user,
    authenticate_user,
    create_session,
    get_user_by_session,
    add_user_xp,
    get_user_by_id,
    get_rank_for_level,
    token_digest,
)
from simulation.challenges import (
    CHALLENGES,
    evaluate_challenge,
    get_challenge_by_id,
)

@pytest.fixture
def auth_db(db_backend):
    """A fresh database for each test, on SQLite and on PostgreSQL (see conftest.py)."""
    return db_backend


@pytest.fixture
def client(auth_db, monkeypatch):
    monkeypatch.setattr("database.models.DB_PATH", auth_db)
    with TestClient(app) as c:
        yield c



def test_user_creation_and_auth(auth_db):
    user = create_user("CommanderNeil", "apollo11pass", db_path=auth_db)
    assert user["id"] is not None
    assert user["username"] == "CommanderNeil"
    assert user["xp"] == 0
    assert user["level"] == 1

    # Verify password authentication
    auth_user = authenticate_user("CommanderNeil", "apollo11pass", db_path=auth_db)
    assert auth_user is not None
    assert auth_user["id"] == user["id"]

    # Wrong password
    assert authenticate_user("CommanderNeil", "wrongpass", db_path=auth_db) is None
    # Nonexistent user
    assert authenticate_user("Nobody", "apollo11pass", db_path=auth_db) is None


def test_duplicate_username_fails(auth_db):
    create_user("BuzzAldrin", "secret123", db_path=auth_db)
    with pytest.raises(ValueError, match="already taken"):
        create_user("BuzzAldrin", "secret456", db_path=auth_db)


def test_session_lifecycle(auth_db):
    user = create_user("MichaelCollins", "columbia1969", db_path=auth_db)
    token = create_session(user["id"], db_path=auth_db)
    assert token is not None

    session_user = get_user_by_session(token, db_path=auth_db)
    assert session_user is not None
    assert session_user["username"] == "MichaelCollins"


def test_user_xp_level_progression(auth_db):
    user = create_user("CarlSagan", "cosmos123", db_path=auth_db)
    assert user["level"] == 1

    # Add XP
    res = add_user_xp(user["id"], 500, db_path=auth_db)
    assert res["xp"] == 500
    assert res["level"] >= 3
    assert res["rank_title"] in {"Lunar Exploration Officer", "Senior Impact Physicist"}


# ---------------------------------------------------------------------------
# Challenge Evaluation Tests
# ---------------------------------------------------------------------------

def test_challenge_listing():
    assert len(CHALLENGES) >= 4
    tycho = get_challenge_by_id("tycho_crater")
    assert tycho is not None
    assert tycho["target_diameter"] == 85000.0


def test_challenge_evaluation_accuracy():
    tycho = get_challenge_by_id("tycho_crater")
    # Simulate high accuracy match
    result = {"crater_diameter": 84500.0, "crater_depth": 4750.0, "energy_joules": 1e18}
    params = {"impact_angle": 45.0}

    evaluation = evaluate_challenge("tycho_crater", result, params)
    assert evaluation["passed"] is True
    assert evaluation["grade"] in ["S", "A"]
    assert evaluation["score"] >= 80.0
    assert evaluation["xp_gain"] >= 100


def test_challenge_grazing_penalty():
    # Grazing skimmer expects low angle <= 20
    result = {"crater_diameter": 2000.0, "crater_depth": 350.0, "energy_joules": 1e14}
    # Steep angle -> penalized
    evaluation = evaluate_challenge("grazing_skimmer", result, {"impact_angle": 80.0})
    assert evaluation["score"] < 60.0
    assert evaluation["grade"] in ["B", "C"]


# ---------------------------------------------------------------------------
# HTTP API Auth & Challenge Endpoints Tests
# ---------------------------------------------------------------------------

def test_api_auth_register_and_login(client):
    username = f"user_{os.urandom(4).hex()}"
    # Register
    reg_res = client.post("/api/auth/register", json={"username": username, "password": "mypassword123"})
    assert reg_res.status_code == 200
    reg_data = reg_res.json()
    token = reg_data["token"]
    assert token is not None
    assert reg_data["user"]["username"] == username

    # Get /api/auth/me
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["username"] == username

    # Login
    login_res = client.post("/api/auth/login", json={"username": username, "password": "mypassword123"})
    assert login_res.status_code == 200
    assert login_res.json()["token"] is not None

    # Logout
    logout_res = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout_res.status_code == 200


def test_api_challenge_run_endpoint(client):
    res = client.get("/api/challenges")
    assert res.status_code == 200
    challenges = res.json()["challenges"]
    assert len(challenges) > 0

    # Run challenge simulation
    payload = {
        "simulation": {
            "impactor_diameter": 25.0,
            "impact_velocity": 18000.0,
            "impact_angle": 45.0,
            "impactor_density": 3000.0,
            "target_density": 2500.0,
            "surface_gravity": 1.62,
        }
    }
    token = client.post("/api/auth/register", json={"username": "MissionRunner", "password": "pass1234"}).json()["token"]
    assert client.post("/api/challenges/apollo_tranquillity/run", json=payload).status_code == 401
    run_res = client.post("/api/challenges/apollo_tranquillity/run", json=payload,
                          headers={"Authorization": f"Bearer {token}"})
    assert run_res.status_code == 200
    data = run_res.json()
    assert "evaluation" in data
    assert "simulation" in data
    assert data["evaluation"]["grade"] in ["S", "A", "B", "C"]


def test_session_expires_after_idle_timeout(auth_db, monkeypatch):
    user = create_user("IdleCommander", "pass1234", db_path=auth_db)
    token = create_session(user["id"], db_path=auth_db)
    assert get_user_by_session(token, db_path=auth_db) is not None

    # Force the session into the past → it must be rejected and removed
    conn = get_connection(auth_db)
    conn.execute(
        "UPDATE user_sessions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE token = ?",
        (token_digest(token),),
    )
    conn.commit()
    conn.close()

    assert get_user_by_session(token, db_path=auth_db) is None
    conn = get_connection(auth_db)
    remaining = conn.execute("SELECT COUNT(*) FROM user_sessions").fetchone()[0]
    conn.close()
    assert remaining == 0


def test_session_use_extends_expiry(auth_db):
    user = create_user("ActiveCommander", "pass1234", db_path=auth_db)
    token = create_session(user["id"], db_path=auth_db)
    conn = get_connection(auth_db)
    before = conn.execute("SELECT expires_at FROM user_sessions WHERE token = ?", (token_digest(token),)).fetchone()[0]
    conn.close()

    get_user_by_session(token, db_path=auth_db)

    conn = get_connection(auth_db)
    after = conn.execute("SELECT expires_at FROM user_sessions WHERE token = ?", (token_digest(token),)).fetchone()[0]
    conn.close()
    assert after >= before


def test_challenge_history_requires_login_and_shows_all_users(client):
    sim = {"simulation": {"impactor_diameter": 8.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}

    a = client.post("/api/auth/register", json={"username": "Alpha", "password": "pass1234"}).json()
    b = client.post("/api/auth/register", json={"username": "Bravo", "password": "pass1234"}).json()
    client.post("/api/challenges/apollo_tranquillity/run", json=sim,
                headers={"Authorization": f"Bearer {a['token']}"})
    client.post("/api/challenges/apollo_tranquillity/run", json=sim,
                headers={"Authorization": f"Bearer {b['token']}"})

    assert client.get("/api/challenges/history").status_code == 401

    res = client.get("/api/challenges/history", headers={"Authorization": f"Bearer {a['token']}"})
    assert res.status_code == 200
    usernames = {r["username"] for r in res.json()["records"]}
    assert usernames == {"Alpha", "Bravo"}


def test_challenge_run_returns_full_user_profile(client):
    reg = client.post("/api/auth/register", json={"username": "Charlie", "password": "pass1234"}).json()
    sim = {"simulation": {"impactor_diameter": 8.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}
    res = client.post("/api/challenges/apollo_tranquillity/run", json=sim,
                      headers={"Authorization": f"Bearer {reg['token']}"}).json()
    assert res["user"]["username"] == "Charlie"
    assert res["user"]["id"] == reg["user"]["id"]


def test_login_page_is_served(client):
    res = client.get("/login")
    assert res.status_code == 200
    assert 'id="auth-form"' in res.text


def test_home_page_is_served(client):
    """Like every page, /home is served to anyone: the page itself checks the session."""
    res = client.get("/home")
    assert res.status_code == 200
    assert 'id="home-latest"' in res.text


def test_the_guest_lobby_is_served(client):
    """/lobby, the lobby for visitors who are not signed in, is served to anyone."""
    res = client.get("/lobby")
    assert res.status_code == 200
    assert 'class="hall-question"' in res.text


# ---------------------------------------------------------------------------
# XP anti-farming
# ---------------------------------------------------------------------------

from simulation.challenges import award_challenge_xp, GRADE_XP


@pytest.mark.parametrize("grade,previous,expected", [
    ("S", None, 150), ("C", None, 25),
    ("S", "C", 125), ("A", "B", 40),
    ("A", "A", 0), ("B", "S", 0), ("C", "C", 0),
])
def test_award_challenge_xp_only_for_improvement(grade, previous, expected):
    assert award_challenge_xp(grade, previous) == expected


def _auth(client, name):
    token = client.post("/api/auth/register", json={"username": name, "password": "pass1234"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_repeating_a_challenge_grade_earns_no_xp(client):
    h = _auth(client, "Farmer")
    sim = {"simulation": {"impactor_diameter": 5.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}
    first = client.post("/api/challenges/apollo_tranquillity/run", json=sim, headers=h).json()
    second = client.post("/api/challenges/apollo_tranquillity/run", json=sim, headers=h).json()
    grade = first["evaluation"]["grade"]
    assert first["evaluation"]["xp_gain"] == GRADE_XP[grade]
    assert second["evaluation"]["xp_gain"] == 0
    assert "Beat it" in second["evaluation"]["xp_note"]


def test_challenge_run_that_fails_to_record_keeps_no_xp(client, auth_db, monkeypatch):
    """The experiment, the XP and the record are one transaction: all kept or none."""
    reg = client.post("/api/auth/register", json={"username": "Halfway", "password": "pass1234"}).json()
    user_id = reg["user"]["id"]

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")
    monkeypatch.setattr("database.models.save_challenge_record", broken)

    sim = {"simulation": {"impactor_diameter": 8.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}
    with pytest.raises(RuntimeError):
        client.post("/api/challenges/apollo_tranquillity/run", json=sim,
                    headers={"Authorization": f"Bearer {reg['token']}"})

    conn = get_connection(auth_db)
    experiments = conn.execute("SELECT COUNT(*) FROM experiments WHERE user_id = ?", (user_id,)).fetchone()[0]
    records = conn.execute("SELECT COUNT(*) FROM challenge_records WHERE user_id = ?", (user_id,)).fetchone()[0]
    xp = conn.execute("SELECT xp FROM users WHERE id = ?", (user_id,)).fetchone()[0]
    conn.close()
    assert (experiments, records, xp) == (0, 0, 0)


def test_xp_awarded_at_the_same_moment_all_counts(auth_db):
    """Each award adds to the stored value; reading xp then writing xp + gain lost XP on PostgreSQL."""
    from concurrent.futures import ThreadPoolExecutor

    user = create_user("Crowd", "pass1234", db_path=auth_db)
    with ThreadPoolExecutor(10) as pool:
        list(pool.map(lambda _: add_user_xp(user["id"], 10, db_path=auth_db), range(20)))
    assert get_user_by_id(user["id"], db_path=auth_db)["xp"] == 200


def test_beating_previous_grade_earns_the_difference(client):
    h = _auth(client, "Improver")
    bad = {"simulation": {"impactor_diameter": 50.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}
    good = {"simulation": {"impactor_diameter": 5.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}
    r1 = client.post("/api/challenges/apollo_tranquillity/run", json=bad, headers=h).json()["evaluation"]
    r2 = client.post("/api/challenges/apollo_tranquillity/run", json=good, headers=h).json()["evaluation"]
    assert r1["grade"] == "C" and r2["grade"] == "S"
    assert r2["xp_gain"] == GRADE_XP["S"] - GRADE_XP["C"]
    assert r2["previous_best_grade"] == "C"


def test_simulation_xp_capped_at_ten_per_day(client):
    h = _auth(client, "Grinder")
    sim = {"impactor_diameter": 10, "impact_velocity": 18000, "impact_angle": 45}
    awarded = [client.post("/api/simulations", json=sim, headers=h).json()["xp_awarded"] for _ in range(11)]
    assert awarded[:10] == [15] * 10
    assert awarded[10] == 0
    assert client.get("/api/auth/me", headers=h).json()["xp"] == 150


# ---------------------------------------------------------------------------
# Guessing passwords: failed sign-ins are limited, passwords have a minimum
# ---------------------------------------------------------------------------

def _login(client, username, password, ip="203.0.113.7", **headers):
    # On Render, Cloudflare sets CF-Connecting-IP to the address it saw
    return client.post("/api/auth/login", json={"username": username, "password": password},
                       headers={"CF-Connecting-IP": ip, **headers})


def test_register_needs_eight_character_password(client):
    short = client.post("/api/auth/register", json={"username": "shorty", "password": "1234567"})
    assert short.status_code == 422
    assert client.post("/api/auth/register", json={"username": "longer", "password": "12345678"}).status_code == 200


def test_sign_in_blocked_after_five_failures(client):
    client.post("/api/auth/register", json={"username": "target", "password": "right-password"})
    assert [_login(client, "target", f"guess{i}").status_code for i in range(5)] == [401] * 5
    blocked = _login(client, "target", "right-password")
    # Blocked before the password is even checked, the right one included
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "900"


def test_other_addresses_are_not_locked_out(client):
    # Only the guesser's address is blocked: guessing wrong on purpose must
    # not lock the account's owner out from elsewhere
    client.post("/api/auth/register", json={"username": "victim", "password": "right-password"})
    for i in range(5):
        _login(client, "victim", f"guess{i}", ip="198.51.100.1")
    assert _login(client, "victim", "right-password", ip="192.0.2.50").status_code == 200


def test_forwarded_headers_do_not_reset_the_count(client):
    # X-Forwarded-For on Render ends with a proxy's address, a different one
    # from request to request, after whatever the client sent; True-Client-IP
    # can be sent by the client too.  Neither may decide who is guessing.
    client.post("/api/auth/register", json={"username": "spoofed", "password": "right-password"})
    for i in range(5):
        _login(client, "spoofed", f"guess{i}", **{"X-Forwarded-For": f"10.0.0.{i}, 10.1.0.{i}",
                                                  "True-Client-IP": f"10.2.0.{i}"})
    assert _login(client, "spoofed", "right-password", **{"X-Forwarded-For": "10.0.0.99, 10.1.0.99",
                                                          "True-Client-IP": "10.2.0.99"}).status_code == 429


def test_account_blocked_after_fifty_failures_from_anywhere(client):
    # A second limit that does not depend on telling addresses apart: if that
    # ever goes wrong again, guessing is still bounded
    client.post("/api/auth/register", json={"username": "spread", "password": "right-password"})
    for i in range(50):
        _login(client, "spread", "wrong", ip=f"198.51.100.{i}")
    assert _login(client, "spread", "right-password", ip="192.0.2.200").status_code == 429


def test_successful_sign_in_clears_the_failures(client):
    client.post("/api/auth/register", json={"username": "forgetful", "password": "right-password"})
    for i in range(4):
        _login(client, "forgetful", f"guess{i}")
    assert _login(client, "forgetful", "right-password").status_code == 200
    assert [_login(client, "forgetful", f"again{i}").status_code for i in range(4)] == [401] * 4


def test_old_failures_stop_counting(auth_db):
    from datetime import datetime, timedelta, timezone
    from database.models import count_login_failures, record_login_failure
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    for minutes_ago in (20, 16, 10, 1):
        record_login_failure("old", "198.51.100.3", now - timedelta(minutes=minutes_ago), db_path=auth_db)
    since = now - timedelta(minutes=15)
    assert count_login_failures("old", "198.51.100.3", since, db_path=auth_db) == 2
    assert count_login_failures("old", "198.51.100.4", since, db_path=auth_db) == 0
    record_login_failure("old", "198.51.100.4", now, db_path=auth_db)
    assert count_login_failures("old", None, since, db_path=auth_db) == 3


# ---------------------------------------------------------------------------
# Session tokens are stored as their SHA-256, like passwords are stored hashed
# ---------------------------------------------------------------------------

def _stored_tokens(db_path):
    conn = get_connection(db_path)
    rows = [r[0] for r in conn.execute("SELECT token FROM user_sessions").fetchall()]
    conn.close()
    return rows


def test_session_token_is_stored_as_its_sha256(auth_db):
    import hashlib
    user = create_user("HashedSession", "pass1234", db_path=auth_db)
    token = create_session(user["id"], db_path=auth_db)
    assert _stored_tokens(auth_db) == [hashlib.sha256(token.encode()).hexdigest()]
    assert get_user_by_session(token, db_path=auth_db)["id"] == user["id"]


def test_value_read_from_the_database_does_not_sign_in(auth_db):
    # What someone who copied the table would have: it is not a token
    user = create_user("CopiedTable", "pass1234", db_path=auth_db)
    create_session(user["id"], db_path=auth_db)
    (stored,) = _stored_tokens(auth_db)
    assert get_user_by_session(stored, db_path=auth_db) is None


def test_logout_deletes_the_hashed_session(auth_db):
    from database.models import delete_session
    user = create_user("LeavingNow", "pass1234", db_path=auth_db)
    token = create_session(user["id"], db_path=auth_db)
    assert delete_session(token, db_path=auth_db) is True
    assert _stored_tokens(auth_db) == []


# ---------------------------------------------------------------------------
# What the signed-in home page reads: how far the next level is, and the
# player's own progress on each challenge
# ---------------------------------------------------------------------------

from simulation.levels import level_for_xp, xp_for_level

# On apollo_tranquillity these grade C and S (see test_beating_previous_grade_earns_the_difference)
SIM_GRADE_C = {"simulation": {"impactor_diameter": 50.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}
SIM_GRADE_S = {"simulation": {"impactor_diameter": 5.0, "impact_velocity": 16000.0, "impact_angle": 45.0}}


@pytest.mark.parametrize("xp,level", [
    (0, 1), (99, 1), (100, 2), (399, 2), (400, 3), (899, 3), (900, 4), (1600, 5),
])
def test_level_for_xp(xp, level):
    assert level_for_xp(xp) == level


def test_each_level_begins_at_its_threshold():
    for level in range(1, 30):
        assert level_for_xp(xp_for_level(level)) == level
        assert level_for_xp(xp_for_level(level + 1) - 1) == level


def test_awarding_xp_stores_the_level_the_formula_gives(auth_db):
    user = create_user("OnTheEdge", "pass1234", db_path=auth_db)
    assert add_user_xp(user["id"], 899, db_path=auth_db)["level"] == 3
    assert add_user_xp(user["id"], 1, db_path=auth_db)["level"] == 4


def test_profile_says_how_far_the_next_level_is(client, auth_db):
    reg = client.post("/api/auth/register", json={"username": "Climber", "password": "pass1234"}).json()
    assert (reg["user"]["level_start_xp"], reg["user"]["next_level_xp"]) == (0, 100)

    add_user_xp(reg["user"]["id"], 640, db_path=auth_db)
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {reg['token']}"}).json()
    assert (me["xp"], me["level"], me["level_start_xp"], me["next_level_xp"]) == (640, 3, 400, 900)

    login = client.post("/api/auth/login", json={"username": "Climber", "password": "pass1234"}).json()
    assert (login["user"]["level_start_xp"], login["user"]["next_level_xp"]) == (400, 900)


def test_each_challenge_has_as_many_stars_as_its_label_shows():
    for ch in CHALLENGES:
        assert ch["stars"] == ch["difficulty"].count("⭐") >= 1


def test_challenge_progress_needs_a_session(client):
    assert client.get("/api/challenges/progress").status_code == 401


def test_challenge_progress_lists_every_mission_untried_for_a_new_player(client):
    h = _auth(client, "Fresh")
    progress = client.get("/api/challenges/progress", headers=h).json()["progress"]
    assert [p["challenge_id"] for p in progress] == [ch["id"] for ch in CHALLENGES]
    assert all((p["attempts"], p["best_grade"], p["last_attempt_at"]) == (0, None, None) for p in progress)
    assert sorted(p["stars"] for p in progress) == [1, 2, 3, 4]
    assert all(p["title"] and p["difficulty"] for p in progress)


def test_challenge_progress_counts_own_attempts_and_keeps_the_best_grade(client, auth_db):
    me, other = _auth(client, "Keeper"), _auth(client, "Someone")
    run = "/api/challenges/{}/run".format
    for sim in (SIM_GRADE_C, SIM_GRADE_S, SIM_GRADE_C):        # best S, though the last try was a C
        client.post(run("apollo_tranquillity"), json=sim, headers=me)
    # Another player's attempts are theirs (history shows everyone's; progress does not)
    client.post(run("apollo_tranquillity"), json=SIM_GRADE_S, headers=other)
    client.post(run("tycho_crater"), json=SIM_GRADE_C, headers=other)

    progress = {p["challenge_id"]: p for p in client.get("/api/challenges/progress", headers=me).json()["progress"]}
    apollo = progress["apollo_tranquillity"]
    assert (apollo["attempts"], apollo["best_grade"]) == (3, "S")
    assert progress["tycho_crater"]["attempts"] == 0

    my_id = client.get("/api/auth/me", headers=me).json()["id"]
    conn = get_connection(auth_db)
    latest = conn.execute(
        "SELECT MAX(created_at) FROM challenge_records WHERE user_id = ? AND challenge_id = ?",
        (my_id, "apollo_tranquillity"),
    ).fetchone()[0]
    conn.close()
    assert apollo["last_attempt_at"] == latest
