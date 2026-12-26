"""
Database module — SQLite / PostgreSQL models & CRUD operations.

This module handles all data persistence for LunaLab experiments.
It is decoupled from the simulation logic and the web API.

Backend selection:
  * DATABASE_URL set (e.g. a Supabase connection string) -> PostgreSQL.
    Use this in production: Render's free tier wipes the local disk on every
    restart, redeploy and spin-down, so a SQLite file there loses all data.
  * otherwise -> a local SQLite file (LUNALAB_DB_PATH or ./lunalab.db).
    Tests and local development use this.
"""

import sqlite3
from contextlib import contextmanager
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from database.migrations import migrate
from simulation.levels import level_for_xp


# ---------------------------------------------------------------------------
# Database path — configurable via environment variable
# ---------------------------------------------------------------------------

_DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "lunalab.db",
)

DB_PATH = os.environ.get("LUNALAB_DB_PATH", _DEFAULT_DB_PATH)

# PostgreSQL connection string (Supabase: use the Session pooler URI, since
# Render has no IPv6 and Supabase's direct connection is IPv6-only).
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip() or None

# Session idle timeout: a token expires after this many minutes without use.
SESSION_TTL_MINUTES = int(os.environ.get("LUNALAB_SESSION_TTL_MINUTES", "30"))


import hashlib
import secrets

# For new accounts (backend/schemas.py RegisterRequest says the same).  Older
# accounts keep their passwords: the minimum is checked only when one is set.
PASSWORD_MIN_LENGTH = 8


def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    """Generate salt and PBKDF2-HMAC-SHA256 password hash."""
    if not salt:
        salt = secrets.token_hex(16)
    pwd_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations=100_000,
    ).hex()
    return pwd_hash, salt


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    """Verify password against salt and expected hash."""
    test_hash, _ = hash_password(password, salt)
    return secrets.compare_digest(test_hash, expected_hash)


def get_rank_for_level(level: int) -> str:
    """Calculate military/scientific commander rank title based on level."""
    if level >= 10:
        return "Chief Lunar Director"
    elif level >= 7:
        return "Planetary Defense Commander"
    elif level >= 5:
        return "Senior Impact Physicist"
    elif level >= 3:
        return "Lunar Exploration Officer"
    elif level >= 2:
        return "Surface Field Specialist"
    return "Cadet Researcher"


# ---------------------------------------------------------------------------
# Connection helper
# ---------------------------------------------------------------------------

def _use_postgres(db_path: Optional[str]) -> bool:
    # An explicit db_path always means a SQLite file (used by tests).
    return DATABASE_URL is not None and db_path is None


class _PgRow:
    """Row that behaves like sqlite3.Row: row["col"], row[0], dict(row), unpacking."""

    __slots__ = ("_cols", "_vals")

    def __init__(self, cols, vals):
        self._cols = cols
        self._vals = tuple(vals)

    def keys(self):
        return list(self._cols)

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._vals[key]
        return self._vals[self._cols.index(key)]

    def __iter__(self):
        return iter(self._vals)

    def __len__(self):
        return len(self._vals)


class _PgCursor:
    def __init__(self, cur, lastrowid=None):
        self._cur = cur
        self.lastrowid = lastrowid
        self.rowcount = cur.rowcount
        self._cols = [d.name for d in cur.description] if cur.description else []

    def fetchone(self):
        row = self._cur.fetchone()
        return None if row is None else _PgRow(self._cols, row)

    def fetchall(self):
        return [_PgRow(self._cols, r) for r in self._cur.fetchall()]


class _PgConnection:
    """Minimal sqlite3-style wrapper over psycopg, so the CRUD code stays the same."""

    def __init__(self, url: str):
        import psycopg  # imported lazily: only needed when DATABASE_URL is set

        # prepare_threshold=None: Supabase's pooler can't keep prepared statements.
        self._conn = psycopg.connect(url, prepare_threshold=None)

    def execute(self, sql: str, params=()):
        sql = sql.replace("?", "%s")
        is_insert = sql.lstrip().upper().startswith("INSERT")
        if is_insert and "RETURNING" not in sql.upper():
            sql = sql.rstrip().rstrip(";") + " RETURNING *"
        cur = self._conn.cursor()
        cur.execute(sql, tuple(params))
        lastrowid = None
        if is_insert and cur.description:
            cols = [d.name for d in cur.description]
            row = cur.fetchone()
            if row is not None and "id" in cols:
                lastrowid = row[cols.index("id")]
        return _PgCursor(cur, lastrowid)

    def executescript(self, script: str) -> None:
        for stmt in script.split(";"):
            if stmt.strip():
                self._conn.execute(stmt)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def _integrity_errors() -> tuple:
    errors = [sqlite3.IntegrityError]
    if DATABASE_URL is not None:
        import psycopg

        errors.append(psycopg.IntegrityError)
    return tuple(errors)


def get_connection(db_path: Optional[str] = None):
    """Return a new connection: PostgreSQL if DATABASE_URL is set, else SQLite."""
    if _use_postgres(db_path):
        return _PgConnection(DATABASE_URL)
    path = db_path or DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def _finish(conn, own: bool) -> None:
    """End a write: commit and close a connection the function opened itself.

    A connection passed in belongs to a transaction (SqlExperimentStore.transaction),
    which commits or rolls back all its writes together.
    """
    if own:
        conn.commit()
        conn.close()


def _release(conn, own: bool) -> None:
    """End a read: close a connection the function opened itself."""
    if own:
        conn.close()


def init_db(db_path: Optional[str] = None) -> None:
    """Bring the schema up to date (see database/migrations.py)."""
    conn = get_connection(db_path)
    try:
        migrate(conn, _use_postgres(db_path))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# CRUD operations
# ---------------------------------------------------------------------------

def save_experiment(data: dict, db_path: Optional[str] = None, conn=None) -> int:
    """
    Insert a new experiment record.

    Parameters
    ----------
    data : dict
        Must contain all the column keys except 'id' and 'created_at'.
        'created_at' is auto-generated if not provided.

    Returns
    -------
    int
        The newly created experiment ID.
    """
    own = conn is None
    if own:
        conn = get_connection(db_path)
    created_at = data.get("created_at", datetime.now(timezone.utc).isoformat())
    cursor = conn.execute(
        """
        INSERT INTO experiments (
            created_at,
            impactor_diameter, impact_velocity, impact_angle,
            impactor_density, target_density, surface_gravity,
            crater_diameter, crater_depth, rim_height,
            ejecta_volume, transient_crater_diameter,
            energy_joules, model_name, warnings_json,
            impact_azimuth, latitude, longitude, surface_elevation,
            user_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            created_at,
            data["impactor_diameter"],
            data["impact_velocity"],
            data["impact_angle"],
            data["impactor_density"],
            data["target_density"],
            data["surface_gravity"],
            data["crater_diameter"],
            data["crater_depth"],
            data["rim_height"],
            data["ejecta_volume"],
            data["transient_crater_diameter"],
            data["energy_joules"],
            data["model_name"],
            data.get("warnings_json", "[]"),
            data.get("impact_azimuth", 0.0),
            data.get("latitude"),
            data.get("longitude"),
            data.get("surface_elevation"),
            data.get("user_id"),
        ),
    )
    experiment_id = cursor.lastrowid
    _finish(conn, own)
    return experiment_id


def get_experiment(experiment_id: int, db_path: Optional[str] = None, conn=None) -> Optional[dict]:
    """Retrieve a single experiment by ID."""
    own = conn is None
    if own:
        conn = get_connection(db_path)
    row = conn.execute(
        "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
    ).fetchone()
    _release(conn, own)
    if row is None:
        return None
    return dict(row)


def get_all_experiments(db_path: Optional[str] = None) -> list[dict]:
    """Retrieve all experiments ordered by creation time descending."""
    conn = get_connection(db_path)
    rows = conn.execute(
        "SELECT * FROM experiments ORDER BY created_at DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_experiments_by_ids(
    ids: list[int], db_path: Optional[str] = None
) -> list[dict]:
    """Retrieve multiple experiments by their IDs."""
    if not ids:
        return []
    conn = get_connection(db_path)
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT * FROM experiments WHERE id IN ({placeholders})", ids
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_experiment(experiment_id: int, owner_id: int, db_path: Optional[str] = None) -> bool:
    """Delete one of owner_id's experiments. Returns True if a row was deleted.

    The owner is part of the WHERE clause, not only checked by the caller: if
    a permission check above is ever wrong, this still deletes nothing that
    belongs to someone else (and never a legacy row, whose user_id is NULL).
    """
    conn = get_connection(db_path)
    cursor = conn.execute(
        "DELETE FROM experiments WHERE id = ? AND user_id = ?", (experiment_id, owner_id)
    )
    conn.commit()
    deleted = cursor.rowcount > 0
    conn.close()
    return deleted


# ---------------------------------------------------------------------------
# User Authentication & Profiles
# ---------------------------------------------------------------------------

def create_user(username: str, password: str, db_path: Optional[str] = None) -> dict:
    """Register a new user with PBKDF2 hashed password."""
    username = username.strip()
    if not username:
        raise ValueError("Username cannot be empty.")
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters.")

    pwd_hash, salt = hash_password(password)
    created_at = datetime.now(timezone.utc).isoformat()

    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            INSERT INTO users (username, password_hash, salt, created_at, xp, level, rank_title)
            VALUES (?, ?, ?, ?, 0, 1, 'Cadet Researcher')
            """,
            (username, pwd_hash, salt, created_at),
        )
        conn.commit()
        user_id = cursor.lastrowid
    except _integrity_errors():
        conn.close()
        raise ValueError(f"Username '{username}' is already taken.")

    user = get_user_by_id(user_id, db_path)
    conn.close()
    return user


def authenticate_user(username: str, password: str, db_path: Optional[str] = None) -> Optional[dict]:
    """Verify username and password, returns user dict if valid."""
    conn = get_connection(db_path)
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
    conn.close()
    if not row:
        return None

    if verify_password(password, row["salt"], row["password_hash"]):
        user_dict = dict(row)
        user_dict.pop("password_hash", None)
        user_dict.pop("salt", None)
        return user_dict
    return None


def record_login_failure(username: str, client_ip: str, now: Optional[datetime] = None,
                         db_path: Optional[str] = None) -> None:
    """Note a failed sign-in, and drop failures too old to count any more."""
    now = now or datetime.now(timezone.utc)
    conn = get_connection(db_path)
    conn.execute(
        "INSERT INTO login_failures (username, client_ip, failed_at) VALUES (?, ?, ?)",
        (username, client_ip, now.isoformat()),
    )
    # A day is far past any lockout window; this keeps the table small
    conn.execute("DELETE FROM login_failures WHERE failed_at < ?", ((now - timedelta(days=1)).isoformat(),))
    conn.commit()
    conn.close()


def count_login_failures(username: str, client_ip: Optional[str], since: datetime,
                         db_path: Optional[str] = None) -> int:
    """Failed sign-ins for this username at or after `since`: from this address, or from any if None."""
    conn = get_connection(db_path)
    if client_ip is None:
        (count,) = conn.execute(
            "SELECT COUNT(*) FROM login_failures WHERE username = ? AND failed_at >= ?",
            (username, since.isoformat()),
        ).fetchone()
    else:
        (count,) = conn.execute(
            "SELECT COUNT(*) FROM login_failures WHERE username = ? AND client_ip = ? AND failed_at >= ?",
            (username, client_ip, since.isoformat()),
        ).fetchone()
    conn.close()
    return count


def clear_login_failures(username: str, client_ip: str, db_path: Optional[str] = None) -> None:
    """Forget the failures once the right password is given."""
    conn = get_connection(db_path)
    conn.execute("DELETE FROM login_failures WHERE username = ? AND client_ip = ?", (username, client_ip))
    conn.commit()
    conn.close()


def record_visit(now: Optional[datetime] = None, db_path: Optional[str] = None) -> int:
    """Count one visit to the site on today's (UTC) row; return the visits so far, all days."""
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    conn = get_connection(db_path)
    # One statement, so two visits at once cannot both read the old count
    conn.execute(
        "INSERT INTO site_visits (day, visits) VALUES (?, 1) "
        "ON CONFLICT (day) DO UPDATE SET visits = site_visits.visits + 1",
        (day,),
    )
    conn.commit()
    conn.close()
    return count_visits(db_path)


def count_visits(db_path: Optional[str] = None) -> int:
    """Visits to the site so far, all days together."""
    conn = get_connection(db_path)
    (total,) = conn.execute("SELECT COALESCE(SUM(visits), 0) FROM site_visits").fetchone()
    conn.close()
    return int(total)


def get_user_by_id(user_id: int, db_path: Optional[str] = None, conn=None) -> Optional[dict]:
    """Retrieve user by ID without sensitive hash fields."""
    own = conn is None
    if own:
        conn = get_connection(db_path)
    row = conn.execute("SELECT id, username, created_at, xp, level, rank_title FROM users WHERE id = ?", (user_id,)).fetchone()
    _release(conn, own)
    if not row:
        return None
    return dict(row)


def _session_expiry(now: datetime) -> str:
    return (now + timedelta(minutes=SESSION_TTL_MINUTES)).isoformat()


def token_digest(token: str) -> str:
    """What user_sessions.token holds for a token: its SHA-256, in hex.

    The token itself goes only to the browser, so a copy of the table signs
    no one in.  One plain SHA-256 is enough here, unlike for passwords: a
    token is 32 random bytes, so there is no list of likely ones to try and
    nothing to slow down, and without a salt the digest can be looked up.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(user_id: int, db_path: Optional[str] = None) -> str:
    """Generate a session token; store its digest in user_sessions and return the token."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    conn = get_connection(db_path)
    conn.execute(
        "INSERT INTO user_sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_digest(token), user_id, now.isoformat(), _session_expiry(now)),
    )
    conn.commit()
    conn.close()
    return token


def get_user_by_session(token: str, db_path: Optional[str] = None) -> Optional[dict]:
    """
    Lookup user by session token.

    Expired sessions are deleted and return None.  A valid session has its
    expiry pushed forward, so it only times out after SESSION_TTL_MINUTES
    of inactivity.
    """
    if not token:
        return None
    digest = token_digest(token)
    now = datetime.now(timezone.utc)
    conn = get_connection(db_path)
    row = conn.execute(
        """
        SELECT u.id, u.username, u.created_at, u.xp, u.level, u.rank_title,
               s.expires_at AS session_expires_at
        FROM user_sessions s
        JOIN users u ON s.user_id = u.id
        WHERE s.token = ?
        """,
        (digest,),
    ).fetchone()
    if not row:
        conn.close()
        return None

    expires_at = row["session_expires_at"]
    if not expires_at or datetime.fromisoformat(expires_at) <= now:
        conn.execute("DELETE FROM user_sessions WHERE token = ?", (digest,))
        conn.commit()
        conn.close()
        return None

    conn.execute(
        "UPDATE user_sessions SET expires_at = ? WHERE token = ?",
        (_session_expiry(now), digest),
    )
    conn.commit()
    conn.close()
    user = dict(row)
    user.pop("session_expires_at")
    return user


def delete_session(token: str, db_path: Optional[str] = None) -> bool:
    """Invalidate session token (logout)."""
    conn = get_connection(db_path)
    cursor = conn.execute("DELETE FROM user_sessions WHERE token = ?", (token_digest(token),))
    conn.commit()
    deleted = cursor.rowcount > 0
    conn.close()
    return deleted


def add_user_xp(user_id: int, xp_gain: int, db_path: Optional[str] = None, conn=None) -> dict:
    """Award XP, update level and military/scientific rank title."""
    own = conn is None
    if own:
        conn = get_connection(db_path)
    # Add in the UPDATE, not in Python: the database adds to the row's latest
    # value under a row lock, so two awards at the same moment cannot overwrite
    # each other (reading xp first and writing xp + gain lost XP on PostgreSQL).
    cursor = conn.execute(
        "UPDATE users SET xp = CASE WHEN xp + ? < 0 THEN 0 ELSE xp + ? END WHERE id = ?",
        (xp_gain, xp_gain, user_id),
    )
    if cursor.rowcount == 0:
        _release(conn, own)
        raise ValueError("User not found.")

    new_xp = conn.execute("SELECT xp FROM users WHERE id = ?", (user_id,)).fetchone()["xp"]
    new_level = level_for_xp(new_xp)   # simulation/levels.py
    new_rank = get_rank_for_level(new_level)

    conn.execute(
        "UPDATE users SET level = ?, rank_title = ? WHERE id = ?",
        (new_level, new_rank, user_id),
    )
    _finish(conn, own)
    return {"user_id": user_id, "xp": new_xp, "level": new_level, "rank_title": new_rank, "xp_gain": xp_gain}



def lock_user(user_id: int, db_path: Optional[str] = None, conn=None) -> None:
    """Hold the user's row until the transaction on `conn` ends.

    A no-op write takes the row lock on PostgreSQL (and the write lock on SQLite),
    so a second transaction for the same user waits instead of reading the same
    state at the same time.
    """
    own = conn is None
    if own:
        conn = get_connection(db_path)
    conn.execute("UPDATE users SET xp = xp WHERE id = ?", (user_id,))
    _finish(conn, own)

# ---------------------------------------------------------------------------
# Challenge Records
# ---------------------------------------------------------------------------

def save_challenge_record(data: dict, db_path: Optional[str] = None, conn=None) -> int:
    """Store completed scientific challenge score & grade."""
    created_at = data.get("created_at", datetime.now(timezone.utc).isoformat())
    own = conn is None
    if own:
        conn = get_connection(db_path)
    cursor = conn.execute(
        """
        INSERT INTO challenge_records (
            user_id, challenge_id, score, grade, diameter_error_pct, depth_error_pct, experiment_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data.get("user_id"),
            data["challenge_id"],
            data["score"],
            data["grade"],
            data["diameter_error_pct"],
            data["depth_error_pct"],
            data.get("experiment_id"),
            created_at,
        ),
    )
    rec_id = cursor.lastrowid
    _finish(conn, own)
    return rec_id


def count_user_experiments_since(user_id: int, since_iso: str, db_path: Optional[str] = None, conn=None) -> int:
    """Number of experiments a user created at or after an ISO-8601 UTC timestamp."""
    own = conn is None
    if own:
        conn = get_connection(db_path)
    (count,) = conn.execute(
        "SELECT COUNT(*) FROM experiments WHERE user_id = ? AND created_at >= ?",
        (user_id, since_iso),
    ).fetchone()
    _release(conn, own)
    return count


GRADES_BEST_FIRST = ("S", "A", "B", "C")


def get_best_challenge_grade(user_id: int, challenge_id: str, db_path: Optional[str] = None, conn=None) -> Optional[str]:
    """Best grade (S > A > B > C) a user has reached on a challenge, or None."""
    own = conn is None
    if own:
        conn = get_connection(db_path)
    rows = conn.execute(
        "SELECT DISTINCT grade FROM challenge_records WHERE user_id = ? AND challenge_id = ?",
        (user_id, challenge_id),
    ).fetchall()
    _release(conn, own)
    grades = {r["grade"] for r in rows}
    return next((g for g in GRADES_BEST_FIRST if g in grades), None)


def get_challenge_progress(user_id: int, db_path: Optional[str] = None) -> dict[str, dict]:
    """Each challenge the user has tried: attempts, best grade (S > A > B > C) and latest attempt."""
    conn = get_connection(db_path)
    rows = conn.execute(
        """
        SELECT challenge_id, grade, COUNT(*) AS attempts, MAX(created_at) AS last_attempt_at
        FROM challenge_records
        WHERE user_id = ?
        GROUP BY challenge_id, grade
        """,
        (user_id,),
    ).fetchall()
    conn.close()

    progress: dict[str, dict] = {}
    for r in rows:
        entry = progress.setdefault(r["challenge_id"], {"attempts": 0, "grades": set(), "last_attempt_at": None})
        entry["attempts"] += int(r["attempts"])
        entry["grades"].add(r["grade"])
        if entry["last_attempt_at"] is None or r["last_attempt_at"] > entry["last_attempt_at"]:
            entry["last_attempt_at"] = r["last_attempt_at"]
    return {
        challenge_id: {
            "attempts": entry["attempts"],
            "best_grade": next((g for g in GRADES_BEST_FIRST if g in entry["grades"]), None),
            "last_attempt_at": entry["last_attempt_at"],
        }
        for challenge_id, entry in progress.items()
    }


def get_user_challenge_records(user_id: Optional[int] = None, limit: int = 20, db_path: Optional[str] = None) -> list[dict]:
    """Retrieve challenge history records (all users when user_id is None)."""
    conn = get_connection(db_path)
    base_sql = """
        SELECT r.*, u.username
        FROM challenge_records r
        LEFT JOIN users u ON r.user_id = u.id
    """
    if user_id is not None:
        rows = conn.execute(
            base_sql + " WHERE r.user_id = ? ORDER BY r.created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            base_sql + " ORDER BY r.created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Experiments as the use cases see them (backend.ports.ExperimentStore)
# ---------------------------------------------------------------------------

class SqlExperimentStore:
    """The experiment, XP and challenge functions above, bound to one database.

    Each call commits on its own, except inside transaction(): there every call
    shares one connection, and the writes are kept or undone together.
    """

    def __init__(self, db_path: Optional[str] = None, conn=None):
        self._db_path = db_path
        self._conn = conn

    @contextmanager
    def transaction(self):
        if self._conn is not None:   # already inside one: join it
            yield self
            return
        conn = get_connection(self._db_path)
        try:
            yield SqlExperimentStore(self._db_path, conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_experiment(self, data: dict) -> int:
        return save_experiment(data, self._db_path, conn=self._conn)

    def get_experiment(self, experiment_id: int) -> Optional[dict]:
        return get_experiment(experiment_id, self._db_path, conn=self._conn)

    def count_user_experiments_since(self, user_id: int, since_iso: str) -> int:
        return count_user_experiments_since(user_id, since_iso, self._db_path, conn=self._conn)

    def add_user_xp(self, user_id: int, xp_gain: int) -> dict:
        return add_user_xp(user_id, xp_gain, self._db_path, conn=self._conn)

    def lock_user(self, user_id: int) -> None:
        lock_user(user_id, self._db_path, conn=self._conn)

    def get_user(self, user_id: int) -> Optional[dict]:
        return get_user_by_id(user_id, self._db_path, conn=self._conn)

    def get_best_challenge_grade(self, user_id: int, challenge_id: str) -> Optional[str]:
        return get_best_challenge_grade(user_id, challenge_id, self._db_path, conn=self._conn)

    def save_challenge_record(self, data: dict) -> int:
        return save_challenge_record(data, self._db_path, conn=self._conn)
