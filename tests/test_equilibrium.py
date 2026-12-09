"""
Tests for crater equilibrium (simulation/equilibrium.py).

The analytical model is checked against the numbers published in Minton et
al. (2019); the Monte Carlo against the analytical model, in the regime
where the two should agree closely and in the one where the simulation is
known to keep a few more craters (see the module docstring).
"""

import functools

import numpy as np
import pytest

from simulation.equilibrium import (
    GEOMETRIC_SATURATION_1,
    EquilibriumModel,
    _Grid,
    expected_counts,
    expected_crater_count,
    fit_slope,
    simulate,
    visibility_coefficient,
)

# Minton et al. (2019) Fig. 18: uniform-equivalent degradation that matches Apollo 15
PAPER = EquilibriumModel()


def mean_final_density(model, seeds, **kwargs):
    runs = [simulate(model, seed=s, **kwargs) for s in range(seeds)]
    return runs[0], np.mean([run.density()[-1] for run in runs], axis=0)


# ---------------------------------------------------------------------------
# Analytical model against the paper
# ---------------------------------------------------------------------------

def test_paper_parameters_give_the_apollo_15_equilibrium():
    # Their Fit 1 to Fassett's Apollo 15 counts: n_eq,1 = 0.0084, beta = 2, 2.2 % of saturation
    assert PAPER.beta == pytest.approx(2.0)
    assert PAPER.n_eq1 == pytest.approx(0.0084, rel=0.01)
    assert PAPER.saturation_fraction() == pytest.approx(0.022, abs=0.001)


def test_visibility_coefficient_follows_from_depth_to_diameter():
    # (d/D)_initial = 0.218, (d/D)_cutoff = 0.050 -> K_v,1 = 0.17 in the paper (0.163 unrounded)
    assert visibility_coefficient() == pytest.approx(0.163, abs=0.001)
    assert visibility_coefficient() == pytest.approx(PAPER.k_v1, rel=0.05)
    with pytest.raises(ValueError):
        visibility_coefficient(dd_initial=0.05, dd_cutoff=0.2)


@pytest.mark.parametrize("eta", [2.5, 3.2, 3.8])
def test_geometric_similarity_gives_slope_two_for_any_production_slope(eta):
    assert EquilibriumModel(eta=eta).beta == pytest.approx(2.0)


def test_slope_departs_from_two_without_geometric_similarity():
    # beta = 2 + (eta - 2)(1 - gamma/psi): the paper's shallow-small-crater visibility, gamma = 2.2
    assert EquilibriumModel(gamma=2.2).beta == pytest.approx(2.0 + 1.2 * (1 - 1.1))


def test_equilibrium_does_not_depend_on_the_production_rate():
    # Production sets both the supply and the wear, so its coefficient cancels
    assert EquilibriumModel(n_p1=1.0).n_eq1 == pytest.approx(EquilibriumModel(n_p1=40.0).n_eq1)


def test_finite_range_converges_to_the_closed_form():
    assert PAPER.equilibrium_in_range(10.0, 0.0, 1e7, points=4000)[0] == pytest.approx(
        PAPER.equilibrium(10.0), rel=0.005)


def test_background_is_the_partial_wear_of_unresolved_craters():
    r, r_min = 20.0, 5.0
    assert r_min < PAPER.r_crit(r)
    assert PAPER.degradation_rate(r, 0.0, r_min) * PAPER.visibility(r) == pytest.approx(
        PAPER.background_rate(r_min))


def test_onset_moves_to_larger_craters_with_time():
    # Small craters reach equilibrium first: the crossover radius grows with X
    assert PAPER.onset(5.0) < PAPER.onset(50.0) < PAPER.onset(500.0)


def test_discreteness_factor_limits():
    # 1 at both ends of 0 < a < 1, symmetric about a = 1/2, where it peaks at 4/pi
    assert EquilibriumModel(eta=2.001).discreteness_factor == pytest.approx(1.0, abs=0.002)
    assert EquilibriumModel(eta=3.999).discreteness_factor == pytest.approx(1.0, abs=0.002)
    assert EquilibriumModel(eta=3.0).discreteness_factor == pytest.approx(4 / np.pi)
    assert (EquilibriumModel(eta=2.8).discreteness_factor
            == pytest.approx(EquilibriumModel(eta=3.2).discreteness_factor))
    assert PAPER.discreteness_factor == pytest.approx(1.2614, abs=1e-4)


@pytest.mark.parametrize("a", [0.3, 0.6])
def test_discreteness_factor_is_the_mean_first_passage_time(a):
    # K_v = 1; doses >= eps with P(> x) = (x/eps)^-a, at rate eps^-a, so the
    # mean-field loss rate is 1/(1-a); doses below eps become a steady drift
    rng = np.random.default_rng(3)
    eps, n = 1e-3, 40_000
    drift = a / (1 - a) * eps ** (1 - a)
    k = np.zeros(n)
    t = np.zeros(n)
    alive = np.ones(n, dtype=bool)
    while alive.any():
        i = np.flatnonzero(alive)
        dt = rng.exponential(eps ** a, i.size)
        crossed = k[i] + drift * dt >= 1
        t[i] += np.where(crossed, (1 - k[i]) / drift, dt)
        k[i] += drift * dt
        alive[i[crossed]] = False
        j = i[~crossed]
        k[j] += eps * rng.random(j.size) ** (-1 / a)
        alive[j[k[j] >= 1]] = False
    model = EquilibriumModel(eta=2.0 + 2.0 * a)
    assert t.mean() / (1 - a) == pytest.approx(model.discreteness_factor, rel=0.01)


def test_model_rejects_parameters_where_the_integrals_diverge():
    with pytest.raises(ValueError):
        EquilibriumModel(eta=1.8)
    with pytest.raises(ValueError):
        EquilibriumModel(eta=4.5, psi=2.0)
    with pytest.raises(ValueError):
        EquilibriumModel(f_e=0.0)


# ---------------------------------------------------------------------------
# Monte Carlo
# ---------------------------------------------------------------------------

def test_simulation_is_reproducible_with_a_seed():
    a = simulate(PAPER, size=300.0, r_min=5.0, seed=7)
    b = simulate(PAPER, size=300.0, r_min=5.0, seed=7)
    assert a.produced == b.produced
    np.testing.assert_array_equal(a.counts, b.counts)


def brute_force_simulation(model, size, r_min, x_end=1.0, n_checkpoints=20, seed=0):
    """
    simulate() as first written: every new crater checks every crater on the
    surface.  Slow, O(craters x surface), but plainly right; simulate() must
    give exactly the same numbers, bit for bit.
    """
    r_max = size / (2.0 * model.f_e)
    rng = np.random.default_rng(seed)
    n = int(rng.poisson(expected_crater_count(model, size, r_min, r_max, x_end)))
    u = rng.uniform(0.0, 1.0, n)
    a, b = r_min ** -model.eta, r_max ** -model.eta
    new_r = (a - u * (a - b)) ** (-1.0 / model.eta)
    new_x = rng.uniform(0.0, size, n)
    new_y = rng.uniform(0.0, size, n)
    formed = np.sort(rng.uniform(0.0, x_end, n))
    background = model.background_rate(r_min)
    radii = np.geomspace(r_min, r_max / 2.0, 12)
    checkpoints = np.linspace(0.0, x_end, n_checkpoints + 1)[1:]
    counts = np.zeros((len(checkpoints), len(radii)), dtype=int)
    craters = []  # [x, y, r, K, formed, K_v]
    c = 0

    def countable(crater, x_now):
        return crater[3] + background * (x_now - crater[4]) < crater[5]

    for j in range(n):
        while c < len(checkpoints) and formed[j] > checkpoints[c]:
            craters = [cr for cr in craters if countable(cr, checkpoints[c])]
            counts[c] = [sum(cr[2] > r for cr in craters) for r in radii]
            c += 1
        for cr in craters:
            dx, dy = abs(cr[0] - new_x[j]), abs(cr[1] - new_y[j])
            dx, dy = min(dx, size - dx), min(dy, size - dy)
            if dx * dx + dy * dy < (model.f_e * new_r[j]) ** 2:
                cr[3] += model.degradation(new_r[j])
        craters = [cr for cr in craters if countable(cr, formed[j])]
        craters.append([new_x[j], new_y[j], new_r[j], 0.0, formed[j], model.visibility(new_r[j])])
    while c < len(checkpoints):
        craters = [cr for cr in craters if countable(cr, checkpoints[c])]
        counts[c] = [sum(cr[2] > r for cr in craters) for r in radii]
        c += 1
    survivors_r = np.array([cr[2] for cr in craters])
    survivors_k = np.array([cr[3] + background * (x_end - cr[4]) for cr in craters])
    return n, counts, survivors_r, survivors_k


@pytest.mark.parametrize("f_e, size, seed", [(4.0, 300.0, 0), (5.0, 400.0, 1), (10.0, 400.0, 2), (20.0, 600.0, 3)])
def test_simulation_matches_the_brute_force_exactly(f_e, size, seed):
    # The cell grid only skips craters too far away to be worn; nothing else changes
    model = EquilibriumModel.calibrated(f_e=f_e)
    n, counts, survivors_r, survivors_k = brute_force_simulation(model, size, 5.0, seed=seed)
    run = simulate(model, size=size, r_min=5.0, seed=seed)
    assert run.produced == n
    np.testing.assert_array_equal(run.counts, counts)
    np.testing.assert_array_equal(run.survivors_r, survivors_r)
    np.testing.assert_array_equal(run.survivors_k, survivors_k)


@pytest.mark.parametrize("cell", [7.0, 25.0, 1000.0])
def test_grid_finds_every_point_within_reach_across_the_periodic_edge(cell):
    size = 500.0
    rng = np.random.default_rng(0)
    xs, ys = rng.uniform(0.0, size, 3000), rng.uniform(0.0, size, 3000)
    xs[:4], ys[:4] = [0.0, size - 1e-9, 0.0, 250.0], [0.0, size - 1e-9, size - 1e-9, 0.0]
    grid = _Grid(size, cell)
    for i in range(len(xs)):
        grid.add(i, xs[i], ys[i])
    queries = [(0.5, 0.5, 30.0), (size - 0.5, 250.0, 60.0), (250.0, 250.0, 240.0), (10.0, 490.0, 5.0)]
    queries += [(x, y, r) for x, y, r in zip(rng.uniform(0, size, 50), rng.uniform(0, size, 50),
                                             rng.uniform(1.0, 200.0, 50))]
    for x, y, reach in queries:
        dx, dy = np.abs(xs - x), np.abs(ys - y)
        dx, dy = np.minimum(dx, size - dx), np.minimum(dy, size - dy)
        within = set(np.flatnonzero(dx * dx + dy * dy < reach * reach).tolist())
        found = grid.near(x, y, reach).tolist()
        assert len(found) == len(set(found))  # no cell visited twice
        assert within <= set(found)

def test_simulation_rejects_unsafe_setups():
    with pytest.raises(ValueError, match="size / \\(2 f_e\\)"):
        simulate(PAPER, size=300.0, r_min=5.0, r_max=100.0)
    with pytest.raises(ValueError, match="outright"):
        simulate(EquilibriumModel(f_e=3.0, k_d1=0.5), size=300.0, r_min=5.0)
    with pytest.raises(ValueError, match="craters"):
        simulate(PAPER, size=1000.0, r_min=1.0, max_craters=1000)


def test_survivors_are_all_still_countable():
    run = simulate(PAPER, size=300.0, r_min=5.0, seed=1)
    assert np.all(run.survivors_k < PAPER.visibility(run.survivors_r))


def test_small_craters_stop_accumulating():
    # Production doubles between X = 0.5 and X = 1; countable small craters barely change
    run, _ = mean_final_density(PAPER, 1, size=500.0, r_min=5.0)
    half = int(np.argmin(np.abs(run.checkpoints - 0.5)))
    assert run.checkpoints[half] == pytest.approx(0.5)
    density = run.density()
    assert density[-1, 0] / density[half, 0] < 1.35
    assert PAPER.production(run.radii[0], 1.0) / PAPER.production(run.radii[0], 0.5) == pytest.approx(2.0)


def test_simulation_matches_the_analytical_model_under_many_small_doses():
    # f_e = 10: every crater here is worn by doses far below its K_v
    run, density = mean_final_density(PAPER, 3, size=500.0, r_min=5.0)
    assert np.all(PAPER.r_crit(run.radii) > run.r_max)
    predicted = PAPER.equilibrium_in_range(run.radii, 0.0, run.r_max)
    ratio = density / predicted
    assert np.all((ratio > 0.85) & (ratio < 1.15)), ratio


def test_simulation_keeps_more_craters_when_doses_are_large():
    # f_e = 3: new craters near r_crit deliver large doses, the overshoot is wasted
    model = EquilibriumModel(f_e=3.0, k_d1=0.15)
    run, density = mean_final_density(model, 3, size=400.0, r_min=3.0)
    small = run.radii < 20.0
    ratio = density[small] / model.equilibrium_in_range(run.radii[small], 0.0, run.r_max)
    # Per-radius counts are noisy; the smallest radius holds most of the craters
    assert 1.0 < ratio[0] < 1.35, ratio
    assert ratio.mean() > 1.03, ratio
    beta, _ = fit_slope(run.radii, density, 3.0, 20.0)
    assert beta == pytest.approx(2.0, abs=0.15)
    assert density[0] < GEOMETRIC_SATURATION_1 * run.radii[0] ** -2 * 0.1


# ---------------------------------------------------------------------------
# Exact expectation of the Monte Carlo
# ---------------------------------------------------------------------------

def test_expected_counts_are_the_production_before_any_wear():
    # At X = 1e-4 almost nothing has been worn away yet: every crater formed still counts
    model = EquilibriumModel.calibrated(f_e=10.0)
    radii = np.array([5.0, 10.0, 20.0])
    expected = expected_counts(model, 1000.0, 5.0, 50.0, radii, [1e-4], paths=2000, grid_points=40)[0]
    produced = (model.production(radii, 1e-4) - model.production(50.0, 1e-4)) * 1000.0 ** 2
    np.testing.assert_allclose(expected, produced, rtol=0.01)


SEEDS = 40
EXPECTATION_CASES = {
    # many small doses: the analytical model is close here too
    "small doses": (EquilibriumModel.calibrated(f_e=10.0), 400.0, 5.0),
    # large doses: the analytical model is off by many standard errors
    "large doses": (EquilibriumModel(f_e=3.0, k_d1=0.15), 300.0, 3.0),
}


@functools.cache
def ensemble(case):
    model, size, r_min = EXPECTATION_CASES[case]
    return [simulate(model, size=size, r_min=r_min, seed=s) for s in range(SEEDS)]


@pytest.mark.parametrize("case", EXPECTATION_CASES)
def test_simulation_matches_its_exact_expectation(case):
    model, size, r_min = EXPECTATION_CASES[case]
    runs = ensemble(case)
    first = runs[0]
    expected = expected_counts(model, size, r_min, first.r_max, first.radii, first.checkpoints,
                               paths=4000, grid_points=40)
    for i in (len(first.checkpoints) // 2, -1):  # halfway and at the end
        counts = np.array([run.counts[i] for run in runs], dtype=float)
        mean = counts.mean(axis=0)
        standard_error = counts.std(axis=0, ddof=1) / np.sqrt(SEEDS)
        z = (mean - expected[i]) / standard_error
        assert np.all(np.abs(z) < 3.0), z


def test_exact_expectation_is_stricter_than_the_analytical_model():
    # The same check against the mean-field prediction fails by far in the large-dose case,
    # so the test above would notice errors of that size
    model, size, _ = EXPECTATION_CASES["large doses"]
    runs = ensemble("large doses")
    counts = np.array([run.counts[-1] for run in runs], dtype=float)
    standard_error = counts.std(axis=0, ddof=1) / np.sqrt(SEEDS)
    mean_field = model.equilibrium_in_range(runs[0].radii, 0.0, runs[0].r_max) * size ** 2
    assert (counts.mean(axis=0)[0] - mean_field[0]) / standard_error[0] > 5.0
