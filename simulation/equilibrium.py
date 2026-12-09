"""
Crater equilibrium — why old lunar surfaces stop recording small craters.

On a surface bombarded long enough, small craters stop accumulating: each
new crater is matched, on average, by an old one worn away until no one can
count it.  The counts of small craters on the lunar maria then follow the
same line everywhere, a cumulative size-frequency distribution (SFD)

    n_eq(>r) = n_eq,1 · r^-β,   β ≈ 2,   n_eq,1 ≈ 0.0084 (r in m; Apollo 15)

a few percent of geometric saturation (0.385 r^-2, circles packed edge to
edge).  This module reproduces that equilibrium with the diffusive
degradation model of Minton et al. (2019), two ways:

1. Analytically (their Section 2.3).  Every crater, when it forms, adds a
   degradation state K_d(r̄) = K_d,1 r̄^ψ (units m², a diffusion "dose")
   uniformly over a circle of radius f_e r̄.  An old crater of radius r is
   no longer countable once its accumulated K reaches the visibility limit
   K_v(r) = K_v,1 r^γ.  With a power-law production n_p(>r) = n_p,1 X r^-η,
   production and degradation balance at

       n_eq(>r) = (η−2)(ψ+2−η) / (π f_e² ψ β) · (K_v,1/K_d,1)^((η−2)/ψ) · r^-β
       β = η + (2−η) γ/ψ

   so with geometrically similar craters (γ = ψ = 2) β = 2 whatever η is.
   (Derived here from their Eqs. 24-29; with the parameters of their Fig. 18
   it gives n_eq,1 = 0.0084, their Apollo 15 fit.)

2. By Monte Carlo.  Craters land one by one at random on a periodic square,
   each adding K_d(r̄) to every countable crater whose centre lies inside its
   degradation circle; a crater whose K reaches K_v(r) is removed.  Craters
   smaller than the simulated range still wear the surface down: their
   contribution is added as a steady background, as in the paper's sub-pixel
   diffusion.  The analytical model averages over space; the simulation
   does not, so comparing the two tests the averaging.

   The two agree where each crater is worn down by many small doses.  Where
   single doses are a sizeable part of K_v (new craters near r_crit, or
   above it) the simulation keeps more craters, 10-35 % in the cases tried,
   more when the range of sizes is wider: the analytical model counts a
   dose of K_d/K_v as that fraction of a crater lost, but a crater is only
   lost when its K crosses K_v, and whatever the last dose overshoots by is
   wasted, so real craters outlive the average.  Treating the crossing as a
   first passage gives the factor in closed form
   (EquilibriumModel.discreteness_factor): 1.26 for η = 3.2, ψ = 2 with an
   unlimited range of sizes.

3. The exact expectation of the Monte Carlo (expected_counts).  Old craters
   never act on one another, so each one's K is on its own a compound Poisson
   process: doses K_d(r̄) from new craters covering it, at a rate that does
   not depend on its size, plus the steady background.  The expected count
   is then the production integrated against E[min(lifetime, X)], found by
   simulating that one-dimensional process.  It holds for any dose size, for
   the finite range [r_min, r_max] and for a finite exposure X, with no
   averaging over space, so the Monte Carlo must match it within its noise;
   tests/test_equilibrium.py checks that.  (Before X ≈ 1 the largest craters
   are not yet in equilibrium: at f_e = 10 on a 2000 m square, counts at
   r_max/2 are about 20 % below their long-run value.)

Units: lengths in metres, densities per m², time as the dimensionless
X = accumulated craters / present-day craters (Hirabayashi et al. 2017),
X = 1 being the present.

References:
    - Minton, D.A., Fassett, C.I., Hirabayashi, M., Howl, B.A. & Richardson,
      J.E. (2019). "The equilibrium size-frequency distribution of small
      craters reveals the effects of distal ejecta on lunar landscape
      morphology." Icarus 326, 63-87.
    - Hirabayashi, M., Minton, D.A. & Fassett, C.I. (2017). "An analytical
      model of crater count equilibrium." Icarus 289, 134-143.
    - Gault, D.E. (1970). "Saturation and equilibrium conditions for impact
      cratering on the lunar surface." Radio Science 5, 273-291.
"""

import math
from dataclasses import dataclass

import numpy as np

# Gault (1970) geometric saturation, cumulative per m² with r in metres
GEOMETRIC_SATURATION_1 = 0.385
# Minton et al. (2019) Fit 1 to Fassett's Apollo 15 counts (beta = 2)
APOLLO15_N_EQ1 = 0.0084


def visibility_coefficient(dd_initial: float = 0.218, dd_cutoff: float = 0.050, a: float = 0.07) -> float:
    """
    K_v,1 from depth-to-diameter ratios (Minton et al. 2019, Eqs. 8-10).

    A crater degrading diffusively has d/D ≈ a² / (K/r² + b)²; it stops being
    counted when d/D falls to the cutoff a trained counter can still see.
    """
    if not 0 < dd_cutoff < dd_initial:
        raise ValueError("need 0 < dd_cutoff < dd_initial")
    return a * (dd_cutoff ** -0.5 - dd_initial ** -0.5)


@dataclass(frozen=True)
class EquilibriumModel:
    """Production, visibility and degradation functions, all power laws."""
    eta: float = 3.2          # production slope (Apollo 15 mare)
    n_p1: float = 4.3         # cumulative production > 1 m at X = 1, m^(η-2)
    k_v1: float = 0.17        # visibility coefficient
    gamma: float = 2.0        # visibility slope
    k_d1: float = 3.127e-3    # per-crater degradation coefficient
    psi: float = 2.0          # degradation slope
    f_e: float = 10.0         # degradation circle radius / crater radius

    def __post_init__(self):
        if not 2.0 < self.eta < self.psi + 2.0:
            # Outside this range one of the degradation integrals diverges
            raise ValueError("need 2 < eta < psi + 2")
        for name in ("n_p1", "k_v1", "gamma", "k_d1", "psi", "f_e"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be > 0")

    @classmethod
    def calibrated(cls, n_eq1: float = APOLLO15_N_EQ1, **params) -> "EquilibriumModel":
        """
        The model whose k_d1 puts the analytical equilibrium at n_eq1.

        Given everything else (in particular f_e), the observed equilibrium
        fixes how much each crater must wear the surface: Eq. 32 of the paper.
        """
        if "k_d1" in params:
            raise ValueError("k_d1 is what calibration sets")
        if n_eq1 <= 0:
            raise ValueError("n_eq1 must be > 0")
        trial = cls(**params)
        # n_eq1 ∝ (k_v1 / k_d1)^((η-2)/ψ); trial.n_eq1 was computed with the default k_d1
        exponent = (trial.eta - 2.0) / trial.psi
        k_d1 = trial.k_d1 * (trial.n_eq1 / n_eq1) ** (1.0 / exponent)
        return cls(**params, k_d1=k_d1)

    # --- the three input functions ---------------------------------------

    def production(self, r, x: float = 1.0):
        """Cumulative craters > r produced per m² by time X."""
        return self.n_p1 * x * np.asarray(r, dtype=float) ** -self.eta

    def visibility(self, r):
        """K_v(r): degradation that makes a crater of radius r uncountable."""
        return self.k_v1 * np.asarray(r, dtype=float) ** self.gamma

    def degradation(self, r_new):
        """K_d(r̄): degradation one new crater adds inside its circle."""
        return self.k_d1 * np.asarray(r_new, dtype=float) ** self.psi

    def r_crit(self, r):
        """New-crater radius whose single dose just erases a crater of radius r."""
        return (self.visibility(r) / self.k_d1) ** (1.0 / self.psi)

    # --- analytical equilibrium ---------------------------------------------

    @property
    def beta(self) -> float:
        return self.eta + (2.0 - self.eta) * self.gamma / self.psi

    @property
    def n_eq1(self) -> float:
        """Coefficient of the equilibrium cumulative SFD, n_eq(>r) = n_eq,1 r^-β."""
        eta, psi = self.eta, self.psi
        return ((eta - 2.0) * (psi + 2.0 - eta) / (math.pi * self.f_e ** 2 * psi * self.beta)
                * (self.k_v1 / self.k_d1) ** ((eta - 2.0) / psi))

    @property
    def discreteness_factor(self) -> float:
        """
        How many more craters survive when wear comes in discrete doses.

        The analytical model wears a crater at the mean rate k', so it lives
        1/k'.  Really its K is a sum of doses whose sizes, relative to K_v,
        follow P(dose > x) ∝ x^-a with a = (η−2)/ψ (doses above K_v erase it
        outright).  K crosses K_v at the first passage of that jump process,
        and for 0 < a < 1, with doses from vanishingly small to unbounded,

            E[lifetime] · k' = sin(πa) / (πa (1−a)) = 1 / (Γ(1+a) Γ(2−a)),

        so every equilibrium density, n_eq,1 included, is this factor higher;
        β is unchanged.  It is 1 at a → 0 and a → 1, at most 4/π (a = ½), and
        1.26 for the Apollo 15 production (η = 3.2, ψ = 2).  A finite range of
        crater sizes truncates the doses and gives less.
        """
        a = (self.eta - 2.0) / self.psi
        return 1.0 / (math.gamma(1.0 + a) * math.gamma(2.0 - a))

    def equilibrium(self, r):
        """Analytical equilibrium cumulative density of countable craters > r, per m²."""
        return self.n_eq1 * np.asarray(r, dtype=float) ** -self.beta

    def saturation_fraction(self, r: float = 1.0) -> float:
        """Equilibrium density as a fraction of geometric saturation at radius r."""
        return float(self.equilibrium(r) / (GEOMETRIC_SATURATION_1 * r ** -2.0))

    def onset(self, r) -> float:
        """X at which production of craters > r first reaches the equilibrium line."""
        return self.equilibrium(r) / self.production(r)

    # --- degradation rate, also for a finite range of new craters -----------

    def degradation_rate(self, r, r_new_min: float = 0.0, r_new_max: float = math.inf):
        """
        k'(r): fraction of countable craters of radius r lost per unit X.

        Counts new craters with r_new_min ≤ r̄ ≤ r_new_max.  Below r_crit each
        new crater wears an old one partway (K_d/K_v of it); above, it erases
        it outright.  Both are weighted by the area π (f_e r̄)² it reaches.
        """
        r = np.asarray(r, dtype=float)
        rc = self.r_crit(r)
        eta, psi = self.eta, self.psi
        lo = np.minimum(r_new_min, rc)
        hi = np.minimum(r_new_max, rc)
        # partial: ∫ K_d(r̄)/K_v(r) · π f_e² r̄² · η n_p1 r̄^(-η-1) dr̄ over [r_new_min, min(r_new_max, rc)]
        partial = np.where(
            hi > lo,
            self.k_d1 / self.visibility(r) * (hi ** (psi + 2 - eta) - lo ** (psi + 2 - eta)) / (psi + 2 - eta),
            0.0)
        # total: ∫ π f_e² r̄² · η n_p1 r̄^(-η-1) dr̄ over [max(r_new_min, rc), r_new_max]
        lo_t = np.maximum(r_new_min, rc)
        upper = 0.0 if math.isinf(r_new_max) else r_new_max ** (2 - eta)
        total = np.where(r_new_max > lo_t, (lo_t ** (2 - eta) - upper) / (eta - 2), 0.0)
        return math.pi * self.f_e ** 2 * eta * self.n_p1 * (partial + total)

    def background_rate(self, r_new_max: float) -> float:
        """dK/dX everywhere from new craters smaller than r_new_max (all in the partial regime)."""
        eta, psi = self.eta, self.psi
        return (math.pi * self.f_e ** 2 * eta * self.n_p1 * self.k_d1
                * r_new_max ** (psi + 2 - eta) / (psi + 2 - eta))

    def equilibrium_in_range(self, r, r_new_min: float = 0.0, r_new_max: float = math.inf, points: int = 400):
        """
        Equilibrium cumulative density > r when only new craters in
        [r_new_min, r_new_max] wear the surface, counting craters up to r_new_max.

        The Monte Carlo simulates a finite range of crater sizes; this is the
        prediction to compare it with.  Integrates dn_eq/dr = (η n_p1 r^(-η-1)) / k'(r).
        """
        r = np.atleast_1d(np.asarray(r, dtype=float))
        out = np.empty_like(r)
        for i, ri in enumerate(r):
            if ri >= r_new_max:
                out[i] = 0.0
                continue
            grid = np.geomspace(ri, r_new_max, points)
            differential = self.eta * self.n_p1 * grid ** (-self.eta - 1) / self.degradation_rate(
                grid, r_new_min, r_new_max)
            out[i] = np.trapezoid(differential, grid)
        return out


# --- Monte Carlo ---------------------------------------------------------------

MAX_EQUILIBRIUM_CRATERS = 300_000
_PROGRESS_EVERY = 2000


@dataclass(frozen=True)
class EquilibriumRun:
    model: EquilibriumModel
    size: float                 # side of the square, m
    r_min: float                # smallest crater simulated individually, m
    r_max: float                # largest crater simulated, m
    x_end: float
    checkpoints: np.ndarray     # X at each snapshot
    radii: np.ndarray           # radii at which the SFD is tabulated
    counts: np.ndarray          # countable craters > radii[j] at checkpoints[i], shape (i, j)
    produced: int
    survivors_r: np.ndarray     # radii of craters countable at the end
    survivors_k: np.ndarray     # their degradation state, m²
    seed: int

    def density(self) -> np.ndarray:
        """Countable cumulative density per m², shape (checkpoints, radii)."""
        return self.counts / self.size ** 2


def expected_crater_count(model: EquilibriumModel, size: float, r_min: float, r_max: float,
                          x_end: float = 1.0) -> float:
    return size ** 2 * float(model.production(r_min, x_end) - model.production(r_max, x_end))




def _capped_lifetimes(model: EquilibriumModel, r: float, r_min: float, r_max: float,
                      horizons, paths: int, rng: np.random.Generator) -> np.ndarray:
    """
    E[min(L, X)] for each X in `horizons`, L the time a crater of radius r
    formed at X = 0 stays countable in simulate(): doses from new craters in
    [r_min, r_max] covering its centre, plus the background, until K ≥ K_v(r).
    """
    eta = model.eta
    a, b = r_min ** (2.0 - eta), r_max ** (2.0 - eta)
    # New craters whose circle π (f_e r̄)² covers a given point, per unit X
    rate = math.pi * model.f_e ** 2 * eta * model.n_p1 * (a - b) / (eta - 2.0)
    background = model.background_rate(r_min)
    k_v = float(model.visibility(r))
    x_end = float(max(horizons))
    t = np.zeros(paths)
    k = np.zeros(paths)                 # doses only; the background is background * t
    death = np.full(paths, np.inf)
    active = np.arange(paths)
    while active.size:
        t_next = t[active] + rng.exponential(1.0 / rate, active.size)
        # The background alone may carry K over K_v before the next dose
        t_cross = (k_v - k[active]) / background
        crossed = t_cross <= t_next
        death[active[crossed]] = t_cross[crossed]
        going = ~crossed & (t_next < x_end)
        active = active[going]
        t[active] = t_next[going]
        u = rng.uniform(0.0, 1.0, active.size)
        # Covering craters' radii: production r̄^(-η-1) weighted by area r̄², by inverse CDF
        k[active] += model.degradation((a - u * (a - b)) ** (1.0 / (2.0 - eta)))
        worn = k[active] + background * t[active] >= k_v
        death[active[worn]] = t[active[worn]]
        active = active[~worn]
    return np.array([np.minimum(death, x).mean() for x in horizons])


def expected_counts(model: EquilibriumModel, size: float, r_min: float, r_max: float,
                    radii, checkpoints, paths: int = 20_000, grid_points: int = 90,
                    seed: int = 0) -> np.ndarray:
    """
    Expected EquilibriumRun.counts of simulate() with the same arguments,
    shape (checkpoints, radii): countable craters > radii[j] at checkpoints[i].

    A crater of radius r' formed at X_f is countable at X with probability
    S(r', X − X_f), so its expected count at X is the production rate times
    ∫₀^X S dτ = E[min(L, X)], integrated over r' in [r, r_max].  The lifetimes
    come from `paths` simulated histories at each of `grid_points` radii; with
    the defaults the result has about 0.1 % noise of its own.
    """
    radii = np.atleast_1d(np.asarray(radii, dtype=float))
    checkpoints = np.atleast_1d(np.asarray(checkpoints, dtype=float))
    rng = np.random.default_rng(seed)
    grid = np.geomspace(r_min, r_max, grid_points)
    lifetimes = np.array([_capped_lifetimes(model, r, r_min, r_max, checkpoints, paths, rng)
                          for r in grid])
    # Craters formed per m² per unit X per ln r', times E[min(L, X)]: shape (grid, checkpoints)
    integrand = model.eta * model.n_p1 * grid[:, None] ** -model.eta * lifetimes
    log_grid = np.log(grid)
    out = np.zeros((len(checkpoints), len(radii)))
    for j, r in enumerate(radii):
        if r >= r_max:
            continue
        r = max(r, r_min)
        above = grid > r
        at_r = [np.interp(math.log(r), log_grid, integrand[:, i]) for i in range(len(checkpoints))]
        out[:, j] = np.trapezoid(np.vstack([at_r, integrand[above]]),
                                 np.concatenate([[math.log(r)], log_grid[above]]), axis=0)
    return out * size ** 2

class _Grid:
    """
    Crater ids by position, in square cells of a periodic square.

    A new crater only wears craters within f_e r of it; the cells let it look
    at those instead of at every crater on the surface, so the time per crater
    stays the same as the square grows.  Removed craters are left in their
    cells (callers filter them out) until rebuild() drops them.
    """

    MAX_CELLS = 256  # per side

    def __init__(self, size: float, cell: float):
        self.size = size
        self.n = max(1, min(self.MAX_CELLS, int(size // cell)))
        self.cell = size / self.n
        self.cells: list[list[int]] = [[] for _ in range(self.n * self.n)]
        self.stored = 0
        self.dead = 0

    def _index(self, x: float) -> int:
        # min() guards against x / cell rounding up to n at x just below size
        return min(int(x / self.cell), self.n - 1)

    def add(self, i: int, x: float, y: float) -> None:
        self.cells[self._index(y) * self.n + self._index(x)].append(i)
        self.stored += 1

    def near(self, x: float, y: float, reach: float) -> np.ndarray:
        """Ids in every cell that a circle of radius `reach` around (x, y) can touch."""
        k = math.ceil(reach / self.cell)
        if 2 * k + 1 >= self.n:
            rows = cols = range(self.n)
        else:
            cx, cy = self._index(x), self._index(y)
            cols = [(cx + d) % self.n for d in range(-k, k + 1)]
            rows = [(cy + d) % self.n for d in range(-k, k + 1)]
        found: list[int] = []
        for row in rows:
            base = row * self.n
            for col in cols:
                found += self.cells[base + col]
        return np.array(found, dtype=np.intp)

    def rebuild(self, ids: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> None:
        """Keep only `ids` (ascending), each in its cell."""
        self.cells = [[] for _ in range(self.n * self.n)]
        cols = np.minimum((xs[ids] / self.cell).astype(np.intp), self.n - 1)
        rows = np.minimum((ys[ids] / self.cell).astype(np.intp), self.n - 1)
        for i, c in zip(ids.tolist(), (rows * self.n + cols).tolist()):
            self.cells[c].append(i)
        self.stored = len(ids)
        self.dead = 0

def simulate(
    model: EquilibriumModel = EquilibriumModel(),
    size: float = 1000.0,
    r_min: float = 5.0,
    r_max: float | None = None,
    x_end: float = 1.0,
    n_checkpoints: int = 20,
    radii=None,
    seed: int = 0,
    max_craters: int = MAX_EQUILIBRIUM_CRATERS,
    progress=None,
) -> EquilibriumRun:
    """
    Bombard a periodic square `size` metres across up to time `x_end`.

    Craters in [r_min, r_max] are placed one by one; smaller ones only add
    the background degradation.  r_max defaults to the largest crater whose
    degradation circle still fits in half the square, so no crater reaches
    around the periodic boundary onto itself.

    `progress`, if given, is called with the fraction of craters placed
    (0-1) every few thousand craters and at the end.
    """
    if size <= 0 or r_min <= 0 or x_end <= 0:
        raise ValueError("size, r_min and x_end must be > 0")
    r_limit = size / (2.0 * model.f_e)
    r_max = r_limit if r_max is None else r_max
    if not r_min < r_max <= r_limit:
        raise ValueError(f"need r_min < r_max <= size / (2 f_e) = {r_limit:g} m")
    if model.r_crit(r_min) < r_min:
        # The background treats every unresolved crater as wearing resolved
        # ones partway; here some would erase them outright instead
        raise ValueError("craters below r_min could erase resolved craters outright: "
                         "need k_v1 r_min^gamma >= k_d1 r_min^psi")
    expected = expected_crater_count(model, size, r_min, r_max, x_end)
    if expected > max_craters:
        raise ValueError(
            f"about {expected:,.0f} craters: use a smaller area, a larger r_min or a smaller x_end "
            f"(limit {max_craters:,})")

    rng = np.random.default_rng(seed)
    n = int(rng.poisson(expected))
    # Radii from the truncated power law, by inverse CDF of r^-η on [r_min, r_max]
    u = rng.uniform(0.0, 1.0, n)
    a, b = r_min ** -model.eta, r_max ** -model.eta
    new_r = (a - u * (a - b)) ** (-1.0 / model.eta)
    new_x = rng.uniform(0.0, size, n)
    new_y = rng.uniform(0.0, size, n)
    formed = np.sort(rng.uniform(0.0, x_end, n))
    new_k = model.degradation(new_r)
    reach2 = (model.f_e * new_r) ** 2
    background = model.background_rate(r_min)

    radii = np.geomspace(r_min, r_max / 2.0, 12) if radii is None else np.asarray(radii, dtype=float)
    checkpoints = np.linspace(0.0, x_end, n_checkpoints + 1)[1:]
    counts = np.zeros((len(checkpoints), len(radii)), dtype=int)

    # Crater j is row j of these arrays; K excludes the background, which every
    # crater gets at the same rate: a crater formed at X has
    # K_total = K + background (X_now - X).  Existing craters never act on one
    # another, only new craters act on them, so a crater's fate depends on its
    # own K alone and the order in which it is removed does not matter.
    ks = np.zeros(n)
    limit = model.visibility(new_r)
    alive = np.zeros(n, dtype=bool)
    grid = _Grid(size, model.f_e * r_min)
    next_checkpoint = 0

    def snapshot(x_now: float, placed: int) -> None:
        """Drop craters the background has worn out, then tabulate."""
        nonlocal next_checkpoint
        ids = np.flatnonzero(alive[:placed])
        worn = ks[ids] + background * (x_now - formed[ids]) >= limit[ids]
        alive[ids[worn]] = False
        ids = ids[~worn]
        counts[next_checkpoint] = (new_r[ids, None] > radii[None, :]).sum(axis=0)
        grid.rebuild(ids, new_x, new_y)
        next_checkpoint += 1

    for j in range(n):
        if progress is not None and j % _PROGRESS_EVERY == 0:
            progress(j / n)
        while next_checkpoint < len(checkpoints) and formed[j] > checkpoints[next_checkpoint]:
            snapshot(checkpoints[next_checkpoint], j)
        ids = grid.near(new_x[j], new_y[j], model.f_e * new_r[j])
        if ids.size:
            ids = ids[alive[ids]]
            dx = np.abs(new_x[ids] - new_x[j])
            dy = np.abs(new_y[ids] - new_y[j])
            dx = np.minimum(dx, size - dx)
            dy = np.minimum(dy, size - dy)
            hit = ids[dx * dx + dy * dy < reach2[j]]
            if hit.size:
                ks[hit] += new_k[j]
                worn = ks[hit] + background * (formed[j] - formed[hit]) >= limit[hit]
                alive[hit[worn]] = False
                grid.dead += int(worn.sum())
        alive[j] = True
        grid.add(j, new_x[j], new_y[j])
        if grid.dead > grid.stored // 2 + 1000:
            # Removed craters stay in the cells until a rebuild; keep them few
            grid.rebuild(np.flatnonzero(alive[:j + 1]), new_x, new_y)
    while next_checkpoint < len(checkpoints):
        snapshot(checkpoints[next_checkpoint], n)

    if progress is not None:
        progress(1.0)
    ids = np.flatnonzero(alive)
    final_k = ks[ids] + background * (x_end - formed[ids])
    return EquilibriumRun(
        model=model, size=size, r_min=r_min, r_max=r_max, x_end=x_end,
        checkpoints=checkpoints, radii=radii, counts=counts, produced=n,
        survivors_r=new_r[ids], survivors_k=final_k, seed=seed,
    )


def fit_slope(radii, density, r_lo: float, r_hi: float) -> tuple[float, float]:
    """Least-squares power law n(>r) = c r^-β over [r_lo, r_hi]; returns (β, c)."""
    radii = np.asarray(radii, dtype=float)
    density = np.asarray(density, dtype=float)
    use = (radii >= r_lo) & (radii <= r_hi) & (density > 0)
    if use.sum() < 2:
        raise ValueError("need at least two non-empty radii in range")
    slope, intercept = np.polyfit(np.log(radii[use]), np.log(density[use]), 1)
    return -slope, math.exp(intercept)
