"""
Shared FastAPI dependencies: who is calling, and the adapters the use cases
are given (backend/ports.py).  This is where the application chooses them.
"""

import os
from functools import lru_cache
from typing import Optional

from fastapi import Header, HTTPException

from backend.ports import ExperimentStore
from database.lola_surface import LOLA_DATA_PATH, LolaSurfaceProvider
from database.models import SqlExperimentStore, get_user_by_session
from terrain.lunar_surface import FallbackSurfaceProvider, LunarSurfaceProvider


def bearer_token(authorization: str) -> str:
    return authorization.replace("Bearer ", "").strip()


def get_current_user_optional(authorization: Optional[str] = Header(None)) -> Optional[dict]:
    """Extract user from Bearer token if provided."""
    if not authorization:
        return None
    return get_user_by_session(bearer_token(authorization))


def require_user(authorization: Optional[str] = Header(None)) -> dict:
    """Dependency: the signed-in user, or 401."""
    user = get_current_user_optional(authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return user


def get_experiment_store() -> ExperimentStore:
    """Dependency: experiments and XP, in the application's database."""
    return SqlExperimentStore()


@lru_cache(maxsize=1)
def get_surface_provider() -> LunarSurfaceProvider:
    """
    Dependency: lunar elevation.  The real LOLA DEM when its data file is
    present, otherwise the procedural fallback.  Loaded once per process.
    """
    if os.path.exists(LOLA_DATA_PATH):
        return LolaSurfaceProvider()
    return FallbackSurfaceProvider()
