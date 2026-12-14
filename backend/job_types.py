"""
The kinds of background job LunaLab runs.

Only work that takes long enough to need it belongs here.  A single
analysis (one inference, a case study, a synthetic surface) takes well
under a second and is served directly by its own endpoint.
"""

import math
from typing import Annotated, Literal, Optional

import numpy as np
from pydantic import BaseModel, Field, model_validator

from backend.jobs import JobContext, JobType
from backend.services import INFERENCE_POSTERIOR_SAMPLES
from simulation.equilibrium import (
    APOLLO15_N_EQ1,
    GEOMETRIC_SATURATION_1,
    EquilibriumModel,
    expected_crater_count,
    fit_slope,
    simulate,
)
from simulation.inference import Observation, infer

# Posterior summaries kept per crater: enough to tabulate and plot the batch
_BATCH_PARAMETERS = ("impactor_diameter", "velocity", "mass", "kinetic_energy")

CraterDiameter = Annotated[float, Field(gt=0, le=3_000_000)]


class InferenceBatchParams(BaseModel):
    """Invert many observed craters, each as POST /api/inference would."""
    crater_diameters: list[CraterDiameter] = Field(
        ..., min_length=1, max_length=500, description="Observed rim-to-rim diameters in metres"
    )
    diameter_error: float = Field(
        0.05, ge=0.01, le=1.0, description="Relative 1σ measurement error (0.05 = 5%)"
    )
    material: Optional[Literal["regolith", "rock"]] = Field(
        None, description="Target scaling; default: regolith for craters up to 125 m, rock above"
    )
    seed: int = Field(
        0, ge=0, le=2**31 - 1,
        description="Seed of the random draws: the same seed gives the same result, exactly"
    )


def run_inference_batch(params: InferenceBatchParams, ctx: JobContext) -> dict:
    total = len(params.crater_diameters)
    craters = []
    ctx.progress(0.0)
    for done, diameter in enumerate(params.crater_diameters, start=1):
        posterior = infer(
            Observation(crater_diameter=diameter, diameter_error=params.diameter_error,
                        material=params.material),
            seed=params.seed,
            # Same as POST /api/inference, so a crater gets the same answer either
            # way; only the summaries are kept (the draws are 300 kB per crater)
            posterior_samples=INFERENCE_POSTERIOR_SAMPLES,
        )
        craters.append({
            "crater_diameter": diameter,
            "material": posterior["observation"]["material"],
            "effective_sample_size": posterior["effective_sample_size"],
            "posterior": {name: posterior["parameters"][name]["posterior"] for name in _BATCH_PARAMETERS},
        })
        ctx.progress(done / total)
    return {"count": total, "craters": craters}


# Craters placed per job, all runs together: about a minute on the free tier
MAX_EQUILIBRIUM_JOB_CRATERS = 400_000
EQUILIBRIUM_CHECKPOINTS = 20
EQUILIBRIUM_RADII = 12
# A crater size is in equilibrium once its lifetime is below this part of the exposure
EQUILIBRIUM_SETTLED_FRACTION = 0.2


class EquilibriumParams(BaseModel):
    """Bombard a square of mare until small craters reach equilibrium (simulation/equilibrium.py)."""
    f_e: float = Field(
        5.0, ge=4.0, le=20.0,
        description="How far each crater wears the surface, in crater radii"
    )
    eta: float = Field(3.2, ge=2.5, le=3.8, description="Slope of the cumulative production function")
    k_d1: Optional[float] = Field(
        None, gt=0, le=1.0,
        description="Wear per crater; default: calibrated so the analytical equilibrium matches Apollo 15"
    )
    size: float = Field(2000.0, ge=200.0, le=2000.0, description="Side of the square, m")
    r_min: float = Field(5.0, ge=2.0, le=20.0, description="Smallest crater simulated one by one, m")
    x_end: float = Field(1.0, gt=0.0, le=1.0, description="Exposure, as a fraction of the present-day crater count")
    runs: int = Field(3, ge=1, le=10, description="Independent runs averaged together")
    seed: int = Field(
        0, ge=0, le=2**31 - 1,
        description="Seed of the first run: the same seed gives the same result, exactly"
    )

    def model(self) -> EquilibriumModel:
        if self.k_d1 is None:
            return EquilibriumModel.calibrated(APOLLO15_N_EQ1, f_e=self.f_e, eta=self.eta)
        return EquilibriumModel(f_e=self.f_e, eta=self.eta, k_d1=self.k_d1)

    @model_validator(mode="after")
    def _feasible(self):
        model = self.model()
        r_max = self.size / (2.0 * model.f_e)
        if r_max <= 2.0 * self.r_min:
            raise ValueError(
                f"The square is too small: with f_e = {self.f_e:g} the largest crater is {r_max:g} m, "
                f"which leaves no range above r_min = {self.r_min:g} m. Use a larger square or a smaller f_e.")
        if model.r_crit(self.r_min) < self.r_min:
            raise ValueError(
                "Each crater wears the surface so hard that craters below r_min would erase "
                "simulated craters outright. Use a larger f_e or a smaller k_d1.")
        craters = expected_crater_count(model, self.size, self.r_min, r_max, self.x_end) * self.runs
        if craters > MAX_EQUILIBRIUM_JOB_CRATERS:
            raise ValueError(
                f"About {craters:,.0f} craters in all; the limit is {MAX_EQUILIBRIUM_JOB_CRATERS:,}. "
                "Use a smaller square, a larger r_min, a shorter exposure or fewer runs.")
        return self


def _floats(values) -> list:
    """JSON-safe list: NaN and infinity become null."""
    return [None if not math.isfinite(v) else float(v) for v in np.asarray(values, dtype=float).ravel()]


def _slope_scatter(radii, final_density, settled, lo: float, hi: float) -> dict:
    """
    Each run's own slope, and the standard error of their mean.

    The craters of one run are not independent samples: a large crater
    erases many small ones at once, so an error computed as if they were
    (counting statistics, or a likelihood fit to every radius) comes out
    several times too small.  Independent runs are independent, so their
    scatter is an honest error; with few runs it is itself rough.
    """
    per_run = []
    for density in final_density:
        use = settled & (density > 0)
        if use.sum() >= 2:
            per_run.append(float(fit_slope(radii[use], density[use], lo, hi)[0]))
    error = float(np.std(per_run, ddof=1) / math.sqrt(len(per_run))) if len(per_run) >= 2 else None
    return {"beta_runs": per_run, "beta_error": error}


def run_equilibrium(params: EquilibriumParams, ctx: JobContext) -> dict:
    model = params.model()
    r_max = params.size / (2.0 * model.f_e)
    radii = np.geomspace(params.r_min, r_max / 2.0, EQUILIBRIUM_RADII)
    runs = []
    ctx.progress(0.0)
    for i in range(params.runs):
        runs.append(simulate(
            model, size=params.size, r_min=params.r_min, r_max=r_max, x_end=params.x_end,
            n_checkpoints=EQUILIBRIUM_CHECKPOINTS, radii=radii, seed=params.seed + i,
            max_craters=MAX_EQUILIBRIUM_JOB_CRATERS,
            progress=lambda f, i=i: ctx.progress((i + f) / params.runs),
        ))
    density = np.array([run.density() for run in runs])          # (runs, checkpoints, radii)
    mean = density.mean(axis=0)
    sd = density.std(axis=0, ddof=1) if params.runs > 1 else np.zeros_like(mean)
    checkpoints = runs[0].checkpoints
    in_range = model.equilibrium_in_range(radii, 0.0, r_max)

    # How long a crater of each size lasts (in X): sizes whose lifetime is a
    # small part of the exposure have forgotten the start and are in equilibrium
    lifetime = 1.0 / model.degradation_rate(radii, 0.0, r_max)
    settled = (lifetime < EQUILIBRIUM_SETTLED_FRACTION * params.x_end) & (mean[-1] > 0)
    slope = None
    if settled.sum() >= 3:
        lo, hi = radii[settled][0], radii[settled][-1]
        beta, coefficient = fit_slope(radii[settled], mean[-1][settled], lo, hi)
        # The finite range of crater sizes bends the analytical curve too: compare like with like
        beta_analytic, _ = fit_slope(radii[settled], in_range[settled], lo, hi)
        slope = {"beta": float(beta), "n_eq1": float(coefficient), "beta_analytic": float(beta_analytic),
                 "r_from": float(lo), "r_to": float(hi), **_slope_scatter(radii, density[:, -1], settled, lo, hi)}

    return {
        "model": {
            "eta": model.eta, "n_p1": model.n_p1, "k_v1": model.k_v1, "gamma": model.gamma,
            "k_d1": model.k_d1, "psi": model.psi, "f_e": model.f_e,
            "beta": model.beta, "n_eq1": model.n_eq1, "saturation_fraction": model.saturation_fraction(),
            "single_dose": model.k_d1 / model.k_v1,
        },
        "size": params.size, "r_min": params.r_min, "r_max": r_max, "x_end": params.x_end,
        "runs": params.runs, "produced": [run.produced for run in runs],
        "radii": _floats(radii),
        "checkpoints": _floats(checkpoints),
        "density_mean": [_floats(row) for row in mean],
        "density_sd": [_floats(row) for row in sd],
        "production": [_floats(model.production(radii, x)) for x in checkpoints],
        "equilibrium": _floats(model.equilibrium(radii)),
        "equilibrium_in_range": _floats(in_range),
        "geometric_saturation": _floats(GEOMETRIC_SATURATION_1 * radii ** -2.0),
        "lifetime": _floats(lifetime),
        "settled": [bool(v) for v in settled],
        "final_ratio": _floats(np.where(in_range > 0, mean[-1] / in_range, np.nan)),
        "slope": slope,
    }


JOB_TYPES: dict[str, JobType] = {
    "inference_batch": JobType(
        params_model=InferenceBatchParams,
        run=run_inference_batch,
        description="Infer the impactor behind each of up to 500 craters.",
        code="simulation.inference",
        settings={"posterior_samples": INFERENCE_POSTERIOR_SAMPLES},
    ),
    "crater_equilibrium": JobType(
        params_model=EquilibriumParams,
        run=run_equilibrium,
        description="Bombard a patch of mare until its small craters reach equilibrium.",
        code="simulation.equilibrium",
        settings={"checkpoints": EQUILIBRIUM_CHECKPOINTS, "radii": EQUILIBRIUM_RADII,
                  "settled_fraction": EQUILIBRIUM_SETTLED_FRACTION, "apollo15_n_eq1": APOLLO15_N_EQ1},
    ),
}
