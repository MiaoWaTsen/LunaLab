"""
Use cases shared by more than one router.

Routers translate HTTP to and from these functions; the functions
orchestrate the simulation and terrain modules.  Storage, elevation data and
the time come in as arguments (backend/ports.py, terrain.lunar_surface): this
module imports no database code, so a test can hand it fakes.
"""

import json
from dataclasses import asdict, dataclass, field
from typing import Optional

from backend.errors import InvalidInput, NotFound
from backend.ports import Clock, ExperimentStore, utc_now
from simulation.crater_model import (
    DEFAULT_IMPACTOR_DENSITY,
    LUNAR_GRAVITY,
    LUNAR_TARGET_DENSITY,
    ImpactParameters,
    ValidationError,
    classify_crater,
    run_simulation,
)
from simulation.challenges import award_challenge_xp, evaluate_challenge, get_challenge_by_id
from terrain.lunar_surface import LunarSurfaceProvider

# Posterior draws per inference.  The reported percentiles are computed from
# these draws, so every caller must use the same number to get the same answer.
INFERENCE_POSTERIOR_SAMPLES = 1000

# Research XP for plain simulations: +15 each, for the first 10 per UTC day.
SIMULATION_XP = 15
DAILY_SIMULATION_XP_LIMIT = 10



@dataclass(frozen=True)
class SimulationInput:
    """What a simulation needs: the router fills it from the API request (backend.schemas)."""
    impactor_diameter: float
    impact_velocity: float
    impact_angle: float
    impactor_density: Optional[float] = None
    target_density: Optional[float] = None
    surface_gravity: Optional[float] = None
    impact_azimuth: float = 0.0
    latitude: Optional[float] = None
    longitude: Optional[float] = None


@dataclass
class SimulationOutcome:
    """What a simulation produced: the router turns it into the API response."""
    experiment_id: int
    crater_diameter: float
    crater_depth: float
    rim_height: float
    ejecta_volume: float
    transient_crater_diameter: float
    energy_joules: float
    model: str
    warnings: list = field(default_factory=list)
    impact_azimuth: float = 0.0
    impact_location: Optional[dict] = None
    crater_type: str = "simple"
    xp_awarded: int = 0


def can_access(exp: dict, user: dict) -> bool:
    """Owners see their experiments; legacy rows with no owner are shared."""
    return exp.get("user_id") is None or exp["user_id"] == user["id"]


def can_modify(exp: dict, user: dict) -> bool:
    """Only owners change or delete; legacy rows are readable by all but belong to no one."""
    return exp.get("user_id") is not None and exp["user_id"] == user["id"]


def get_owned_experiment(experiment_id: int, user: dict, store: ExperimentStore) -> dict:
    exp = store.get_experiment(experiment_id)
    if exp is None or not can_access(exp, user):
        # 404 rather than 403 so other users' experiment ids are not revealed
        raise NotFound("Experiment not found.")
    return exp


def with_crater_type(exp: dict) -> dict:
    """Derive crater morphology class (not stored in the database)."""
    return {**exp, "crater_type": classify_crater(exp["crater_diameter"], exp["surface_gravity"])}


def simulate_and_save(req: SimulationInput, user: dict, store: ExperimentStore,
                      surface: LunarSurfaceProvider, clock: Clock = utc_now) -> SimulationOutcome:
    """Run a crater-scaling simulation, persist it and award research XP."""

    # Build domain object
    params = ImpactParameters(
        impactor_diameter=req.impactor_diameter,
        impact_velocity=req.impact_velocity,
        impact_angle=req.impact_angle,
        impactor_density=req.impactor_density or DEFAULT_IMPACTOR_DENSITY,
        target_density=req.target_density or LUNAR_TARGET_DENSITY,
        surface_gravity=req.surface_gravity or LUNAR_GRAVITY,
    )

    # Fetch elevation if location is provided
    elevation = None
    if req.latitude is not None and req.longitude is not None:
        try:
            elevation = surface.get_elevation(req.latitude, req.longitude)
        except ValueError as e:
            raise InvalidInput(str(e))

    # Run simulation (may raise ValidationError)
    try:
        result = run_simulation(params)
    except ValidationError as e:
        raise InvalidInput(str(e))

    # Persist to database
    experiment_data = {
        "impactor_diameter": params.impactor_diameter,
        "impact_velocity": params.impact_velocity,
        "impact_angle": params.impact_angle,
        "impactor_density": params.impactor_density,
        "target_density": params.target_density,
        "surface_gravity": params.surface_gravity,
        "crater_diameter": result.crater_diameter,
        "crater_depth": result.crater_depth,
        "rim_height": result.rim_height,
        "ejecta_volume": result.ejecta_volume,
        "transient_crater_diameter": result.transient_crater_diameter,
        "energy_joules": result.energy_joules,
        "model_name": result.model_name,
        "warnings_json": json.dumps(result.warnings),
        "impact_azimuth": req.impact_azimuth,
        "latitude": req.latitude,
        "longitude": req.longitude,
        "surface_elevation": elevation,
        "user_id": user["id"],
    }
    experiment_id = store.save_experiment(experiment_data)

    # Research XP, capped per UTC day (this experiment is already counted)
    day_start = clock().replace(hour=0, minute=0, second=0, microsecond=0)
    runs_today = store.count_user_experiments_since(user["id"], day_start.isoformat())
    xp_awarded = SIMULATION_XP if runs_today <= DAILY_SIMULATION_XP_LIMIT else 0
    if xp_awarded:
        store.add_user_xp(user["id"], xp_awarded)

    impact_loc = None
    if req.latitude is not None and req.longitude is not None:
        impact_loc = {
            "latitude": req.latitude,
            "longitude": req.longitude,
            "elevation": elevation
        }

    return SimulationOutcome(
        experiment_id=experiment_id,
        crater_diameter=result.crater_diameter,
        crater_depth=result.crater_depth,
        rim_height=result.rim_height,
        ejecta_volume=result.ejecta_volume,
        transient_crater_diameter=result.transient_crater_diameter,
        energy_joules=result.energy_joules,
        model=result.model_name,
        warnings=[{"field": w["field"], "message": w["message"]} for w in result.warnings],
        impact_azimuth=req.impact_azimuth,
        impact_location=impact_loc,
        crater_type=result.crater_type,
        xp_awarded=xp_awarded,
    )


def run_challenge(challenge_id: str, req: SimulationInput, user: dict, store: ExperimentStore,
                  surface: LunarSurfaceProvider, clock: Clock = utc_now) -> dict:
    """Run a simulation as a challenge attempt: grade it, award XP and record it.

    The experiment, both XP awards and the challenge record are written in one
    transaction: if any write fails, none of them is kept.  The user's row is
    locked for the run, so a user's runs at the same moment are graded one after
    another against each other's results.
    """
    if not get_challenge_by_id(challenge_id):
        raise NotFound("Challenge mission not found.")

    with store.transaction() as tx:
        # One run per user at a time: two runs at once would both read the same
        # best grade and both be paid in full for it
        tx.lock_user(user["id"])
        sim_res = simulate_and_save(req, user, tx, surface, clock)
        eval_res = evaluate_challenge(
            challenge_id,
            {
                "crater_diameter": sim_res.crater_diameter,
                "crater_depth": sim_res.crater_depth,
                "energy_joules": sim_res.energy_joules,
            },
            asdict(req),
        )

        previous_best = tx.get_best_challenge_grade(user["id"], challenge_id)
        xp = award_challenge_xp(eval_res["grade"], previous_best)
        eval_res["xp_gain"] = xp
        eval_res["previous_best_grade"] = previous_best
        if xp == 0:
            eval_res["xp_note"] = f"No XP: your best grade on this mission is already {previous_best}. Beat it to earn more."
        elif previous_best:
            eval_res["xp_note"] = f"New best (previous {previous_best}): you earn the difference."
        tx.add_user_xp(user["id"], xp)

        eval_res["record_id"] = tx.save_challenge_record({
            "user_id": user["id"],
            "challenge_id": challenge_id,
            "score": eval_res["score"],
            "grade": eval_res["grade"],
            "diameter_error_pct": eval_res["diameter_error_pct"],
            "depth_error_pct": eval_res["depth_error_pct"],
            "experiment_id": sim_res.experiment_id,
        })
        updated_user = tx.get_user(user["id"])

    return {"evaluation": eval_res, "simulation": sim_res, "user": updated_user}
