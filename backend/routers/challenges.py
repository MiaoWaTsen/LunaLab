"""Gamified challenge missions."""

from dataclasses import asdict

from fastapi import APIRouter, Depends

from backend.deps import get_experiment_store, get_surface_provider, require_user
from backend.ports import ExperimentStore
from backend.schemas import ChallengeSubmitRequest, SimulationResponse
from backend.services import SimulationInput, run_challenge as run_challenge_use_case
from database.models import get_challenge_progress, get_user_challenge_records
from simulation.challenges import CHALLENGES
from terrain.lunar_surface import LunarSurfaceProvider

router = APIRouter(prefix="/api/challenges", tags=["challenges"])


@router.get("")
def list_challenges():
    """List all available scientific crater challenge missions."""
    return {"challenges": CHALLENGES}


@router.post("/{challenge_id}/run")
def run_challenge(challenge_id: str, req: ChallengeSubmitRequest, user: dict = Depends(require_user),
                  store: ExperimentStore = Depends(get_experiment_store),
                  surface: LunarSurfaceProvider = Depends(get_surface_provider)):
    """Run a simulation as a challenge attempt, grade it and award XP (backend.services.run_challenge)."""
    result = run_challenge_use_case(challenge_id, SimulationInput(**req.simulation.model_dump()), user, store, surface)
    return {**result, "simulation": SimulationResponse(**asdict(result["simulation"]))}


@router.get("/history")
def get_challenge_history(user: dict = Depends(require_user)):
    """Retrieve recent challenge mission attempts from all users (login required)."""
    records = get_user_challenge_records(limit=50)
    return {"records": records}


@router.get("/progress")
def challenge_progress(user: dict = Depends(require_user)):
    """The caller's own progress on every mission, in mission order (history is everyone's)."""
    done = get_challenge_progress(user["id"])
    progress = []
    for ch in CHALLENGES:
        mine = done.get(ch["id"], {})
        progress.append({
            "challenge_id": ch["id"],
            "title": ch["title"],
            "difficulty": ch["difficulty"],
            "stars": ch["stars"],
            "attempts": mine.get("attempts", 0),
            "best_grade": mine.get("best_grade"),
            "last_attempt_at": mine.get("last_attempt_at"),
        })
    return {"progress": progress}
