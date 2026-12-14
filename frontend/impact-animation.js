/**
 * LunaLab — impact animation.
 *
 * Plays the impact behind an experiment's result: the impactor arriving at
 * its angle and heading, the flash, the transient cavity opening, the ejecta
 * curtain flying out on ballistic arcs, and the cavity collapsing to the
 * final crater the scaling model predicted.
 *
 * The end state is the model's numbers (final diameter, depth, rim height,
 * crater type, the same profile as the terrain map).  The way there is
 * simplified, from published scaling relations:
 *
 *   excavation time   t_ex ≈ 0.8 √(D_t / g)                    (Melosh 1989)
 *   cavity growth     r(t) = R_t (t / t_ex)^0.3
 *   ejection speed    v(x) = C₁ √(g R_t) (x/R_t)^(−1/μ) (1 − x/R_t)^p
 *                     sand/fly ash target (C7): C₁ 0.55, μ 0.4, p 0.3, n₂ 1  (Housen & Holsapple 2011,
 *                     as tabulated by Cheng et al. 2016, Planet. Space Sci. 121, Table 2)
 *   flight            45° launch, no air, lunar gravity: range v²/g
 *   ejecta azimuth    the downrange bias, uprange forbidden zone and butterfly
 *                     pattern of terrain/asymmetric_crater.py
 *
 * Not a hydrocode: no shock physics, no vapour, a flat target.  Playback
 * is compressed (real time runs faster later in the impact); the clock
 * shows real time.
 *
 * Loaded as a module; exposes window.LunaImpact.show(result, params).
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const LUNAR_GRAVITY = 1.62;
const SCENE_HALF = 8;            // the ground spans ±8 final radii, fading into the dark
const GRID = 260;
const GROUND = 0.5, FRESH_EJECTA = 0.32;   // grey levels: old surface, extra for fresh ejecta
const PARTICLES = 5000;
const PLAYBACK_SECONDS = 10;
const APPROACH_SECONDS = 1.2;    // before contact, not to scale

// Ejection (Housen & Holsapple 2011, sand/fly ash target C7)
const C1 = 0.55, MU = 0.4, P = 0.3;
const LAUNCH_ANGLE = Math.PI / 4;

// Crater profile, as terrain/crater_terrain.py
const COMPLEX_FLOOR = 0.40, CENTRAL_PEAK_HEIGHT = 0.30, CENTRAL_PEAK_WIDTH = 0.12;
const BASIN_FLOOR = 0.60, PEAK_RING_RADIUS = 0.45, PEAK_RING_HEIGHT = 0.20, PEAK_RING_WIDTH = 0.06;
// Oblique ejecta, as terrain/asymmetric_crater.py
const ASYMMETRIC_EJECTA_ANGLE = 45, BUTTERFLY_EJECTA_ANGLE = 10;

// ---------------------------------------------------------------------------
// Physics (SI units)
// ---------------------------------------------------------------------------

/** Final crater elevation at r / R = s (metres), the terrain map's profile. */
function finalProfile(s, depth, rim, type) {
    if (s > 1) return rim * s ** -3;
    if (type === 'simple') return -depth + (depth + rim) * s * s;
    const floor = type === 'basin' ? BASIN_FLOOR : COMPLEX_FLOOR;
    const t = Math.min(1, Math.max(0, (s - floor) / (1 - floor)));
    let z = -depth + (depth + rim) * t * t;
    z += type === 'basin'
        ? PEAK_RING_HEIGHT * depth * Math.exp(-(((s - PEAK_RING_RADIUS) / PEAK_RING_WIDTH) ** 2))
        : CENTRAL_PEAK_HEIGHT * depth * Math.exp(-((s / CENTRAL_PEAK_WIDTH) ** 2));
    return z;
}

/** Relative ejecta weight at azimuth phi from downrange (0) to uprange (π). */
function ejectaWeight(phi, angle) {
    const a = Math.min(2, Math.max(0, (ASYMMETRIC_EJECTA_ANGLE - angle) / 20));
    const b = Math.min(1, Math.max(0, (BUTTERFLY_EJECTA_ANGLE - angle) / BUTTERFLY_EJECTA_ANGLE));
    return (1 - b) * Math.max(0, 1 + a * Math.cos(phi)) + b * 2 * Math.sin(phi) ** 2;
}

export function impactPlan(result, params) {
    const g = params.surface_gravity > 0 ? params.surface_gravity : LUNAR_GRAVITY;
    const R = result.crater_diameter / 2;
    const Rt = result.transient_crater_diameter / 2;
    const tEx = 0.8 * Math.sqrt(result.transient_crater_diameter / g);
    return {
        g, R, Rt,
        transientDepth: result.transient_crater_diameter / (2 * Math.SQRT2),
        depth: result.crater_depth,
        rim: result.rim_height,
        type: result.crater_type || 'simple',
        angle: params.impact_angle ?? 45,
        azimuth: params.impact_azimuth ?? 0,
        impactorDiameter: params.impactor_diameter,
        tEx,
        tModified: 2 * tEx,
        cavityRadius: t => (t <= 0 ? 0 : Rt * Math.min(1, (t / tEx) ** 0.3)),
        launchTime: x => tEx * (x / Rt) ** (1 / 0.3),
        launchSpeed: x => C1 * Math.sqrt(g * Rt) * (x / Rt) ** (-1 / MU) * Math.max(0, 1 - x / Rt) ** P,
    };
}

// ---------------------------------------------------------------------------
// Scene
// ---------------------------------------------------------------------------

let view = null;   // the one animation on the page

function buildView(container) {
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(container.clientWidth, container.clientHeight);
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x05070d);
    scene.fog = new THREE.Fog(0x05070d, 6, 12);
    const camera = new THREE.PerspectiveCamera(40, container.clientWidth / container.clientHeight, 0.01, 200);
    camera.position.set(0, 2.3, 4.4);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0, -0.1, 0);
    controls.maxPolarAngle = Math.PI * 0.49;
    controls.update();

    // A low Sun, so the relief casts long shading as on the real Moon
    const sun = new THREE.DirectionalLight(0xffffff, 2.6);
    sun.position.set(-6, 2.2, 3);
    scene.add(sun, new THREE.AmbientLight(0xffffff, 0.18));
    const flashLight = new THREE.PointLight(0xfff1c8, 0, 0, 1.5);
    flashLight.position.set(0, 0.2, 0);
    scene.add(flashLight);

    const groundGeometry = new THREE.PlaneGeometry(2 * SCENE_HALF, 2 * SCENE_HALF, GRID, GRID);
    groundGeometry.rotateX(-Math.PI / 2);
    // Fresh ejecta is brighter than the weathered surface around it, as
    // around young lunar craters: the ground is coloured by what has landed
    groundGeometry.setAttribute('color', new THREE.BufferAttribute(
        new Float32Array(groundGeometry.attributes.position.count * 3).fill(GROUND), 3));
    const ground = new THREE.Mesh(groundGeometry, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.95 }));
    scene.add(ground);

    const particleGeometry = new THREE.BufferGeometry();
    particleGeometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(PARTICLES * 3), 3));
    const particles = new THREE.Points(particleGeometry, new THREE.PointsMaterial({
        color: 0xd8d2c4, size: 0.035, transparent: true, opacity: 0.85, depthWrite: false,
    }));
    scene.add(particles);

    const impactor = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 16),
                                    new THREE.MeshStandardMaterial({ color: 0x5b4a3c, roughness: 0.8 }));
    scene.add(impactor);

    const glowTexture = (() => {
        const c = document.createElement('canvas');
        c.width = c.height = 128;
        const ctx = c.getContext('2d');
        const grad = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
        grad.addColorStop(0, 'rgba(255,255,240,1)');
        grad.addColorStop(0.3, 'rgba(255,220,150,0.6)');
        grad.addColorStop(1, 'rgba(255,160,60,0)');
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, 128, 128);
        return new THREE.CanvasTexture(c);
    })();
    const flash = new THREE.Sprite(new THREE.SpriteMaterial({
        map: glowTexture, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false,
    }));
    scene.add(flash);

    new ResizeObserver(() => {
        renderer.setSize(container.clientWidth, container.clientHeight);
        camera.aspect = container.clientWidth / container.clientHeight;
        camera.updateProjectionMatrix();
    }).observe(container);

    return { renderer, scene, camera, controls, ground, particles, impactor, flash, flashLight };
}

/** Everything that depends on the experiment: particles, landing times per vertex. */
function prepare(plan) {
    const R = plan.R;
    // Direction of travel: azimuth clockwise from north (−z), east is +x
    const az = plan.azimuth * Math.PI / 180;
    const travel = new THREE.Vector3(Math.sin(az), 0, -Math.cos(az));
    const side = new THREE.Vector3(-travel.z, 0, travel.x);

    // Ejecta particles: excavated area sampled uniformly inside the cavity,
    // azimuth weighted for an oblique impact
    const maxWeight = 3;
    const ejecta = [];
    while (ejecta.length < PARTICLES) {
        const phi = Math.random() * 2 * Math.PI;
        if (Math.random() * maxWeight > ejectaWeight(phi, plan.angle)) continue;
        const x = plan.Rt * Math.sqrt(0.04 + 0.92 * Math.random());
        const v = plan.launchSpeed(x);
        const dir = travel.clone().multiplyScalar(Math.cos(phi)).addScaledVector(side, Math.sin(phi));
        ejecta.push({
            x, dir,
            t0: plan.launchTime(x),
            vh: v * Math.cos(LAUNCH_ANGLE),
            vz: v * Math.sin(LAUNCH_ANGLE),
            flight: 2 * v * Math.sin(LAUNCH_ANGLE) / plan.g,
        });
    }

    // When the blanket arrives at each radius: the ejecta landing there
    // left from the radius whose range reaches it (inner material flies farther)
    const table = [];
    for (let i = 1; i <= 200; i++) {
        const x = plan.Rt * (0.2 + 0.79 * i / 200);
        const v = plan.launchSpeed(x);
        table.push({ land: x + v * v / plan.g, time: plan.launchTime(x) + 2 * v * Math.sin(LAUNCH_ANGLE) / plan.g });
    }
    table.sort((a, b) => a.land - b.land);
    const arrival = r => {
        if (r <= table[0].land) return table[0].time;
        for (let i = 1; i < table.length; i++) {
            if (table[i].land >= r) {
                const k = (r - table[i - 1].land) / (table[i].land - table[i - 1].land);
                return table[i - 1].time + k * (table[i].time - table[i - 1].time);
            }
        }
        return Infinity;
    };

    const positions = view.ground.geometry.attributes.position;
    const vertices = [];
    let lastLanding = plan.tModified;
    for (let i = 0; i < positions.count; i++) {
        const sx = positions.getX(i), sz = positions.getZ(i);
        const s = Math.hypot(sx, sz);              // r / R
        const t = s > 1 ? arrival(s * R) : 0;
        if (s <= 5 && isFinite(t)) lastLanding = Math.max(lastLanding, t);
        // Blanket thickness follows the ejecta's azimuthal weight
        const phi = Math.atan2(sx * side.x + sz * side.z, sx * travel.x + sz * travel.z);
        vertices.push({ s, arrival: t, weight: ejectaWeight(phi, plan.angle) });
    }
    // Normalise the weights to unit mean around the crater, as the terrain does
    let mean = 0;
    for (let k = 0; k < 720; k++) mean += ejectaWeight(k / 720 * 2 * Math.PI, plan.angle);
    mean /= 720;
    for (const v of vertices) v.weight /= mean;

    return { travel, ejecta, vertices, end: lastLanding * 1.05 };
}

function elevationAt(plan, vertex, t) {
    const { s } = vertex;
    const r = s * plan.R;
    const R = plan.R;
    if (t <= 0) return 0;

    // Excavation: a paraboloid cavity opening to the transient crater
    const rc = plan.cavityRadius(t);
    const growth = rc / plan.Rt;
    const dc = plan.transientDepth * growth;
    let cavity = 0;
    if (r < rc) cavity = -dc * (1 - (r / rc) ** 2);
    const rimUplift = plan.rim * growth * Math.exp(-(((r - rc) / (0.15 * rc + 1e-9)) ** 2));
    let z = cavity + rimUplift;

    // Modification: the cavity relaxes to the final crater
    if (t > plan.tEx) {
        const k = Math.min(1, (t - plan.tEx) / (plan.tModified - plan.tEx));
        const ease = k * k * (3 - 2 * k);
        const final = s <= 1 ? finalProfile(s, plan.depth, plan.rim, plan.type) : 0;
        z = z + (final - z) * ease;
    }

    // Ejecta blanket, laid down as the ejecta lands
    if (s > 1 && t > vertex.arrival) {
        const fade = Math.min(1, (t - vertex.arrival) / (0.1 * vertex.arrival + 1e-9));
        z += finalProfile(s, plan.depth, plan.rim, plan.type) * vertex.weight * fade;
    }
    return z / R;
}

/** 0..1: how much fresh ejecta (or freshly exposed rock) covers this point. */
function freshness(plan, vertex, t) {
    if (t <= 0) return 0;
    const { s } = vertex;
    if (s <= 1) {
        // Rock the cavity opened is fresh at once; the wall beyond the
        // transient cavity is fresh once it has slumped in (a basin's
        // transient cavity is only half the final crater)
        if (plan.cavityRadius(t) / plan.R >= s) return 0.6;
        return t > plan.tEx ? 0.6 * Math.min(1, (t - plan.tEx) / (plan.tModified - plan.tEx)) : 0;
    }
    if (t <= vertex.arrival) return 0;
    const fade = Math.min(1, (t - vertex.arrival) / (0.1 * vertex.arrival + 1e-9));
    // Thick near the rim, thinning outward; brightness follows the cube-law blanket
    return Math.min(1, 1.6 * s ** -1.5 * vertex.weight) * fade;
}

function phaseAt(plan, t, end) {
    if (t < 0) return 'Approach';
    if (t < 0.03 * plan.tEx) return 'Contact and compression';
    if (t < plan.tEx) return 'Excavation: the transient cavity opens';
    if (t < plan.tModified) return 'Modification: the cavity collapses';
    if (t < end * 0.95) return 'Ejecta still landing';
    return 'Final crater';
}

function formatSeconds(t) {
    if (t < 0) return '—';
    if (t < 10) return `${t.toFixed(2)} s`;
    if (t < 120) return `${t.toFixed(1)} s`;
    return `${(t / 60).toFixed(1)} min`;
}

// ---------------------------------------------------------------------------
// Playback
// ---------------------------------------------------------------------------

const state = { plan: null, prep: null, progress: 0, playing: false, last: 0 };

/** Real time (s) at a playback progress p ∈ [−approach, 1]: slow at first, faster later. */
function realTime(p, end) {
    return p < 0 ? p : end * p * p;
}

function draw() {
    const { plan, prep } = state;
    if (!plan) return;
    const t = realTime(state.progress, prep.end);

    // Ground
    const positions = view.ground.geometry.attributes.position;
    const colors = view.ground.geometry.attributes.color;
    for (let i = 0; i < positions.count; i++) {
        const v = prep.vertices[i];
        positions.setY(i, elevationAt(plan, v, t));
        const grey = GROUND + FRESH_EJECTA * freshness(plan, v, t);
        colors.setXYZ(i, grey, grey, grey * 0.97);
    }
    positions.needsUpdate = true;
    colors.needsUpdate = true;
    view.ground.geometry.computeVertexNormals();

    // Impactor: in along its path before contact, gone after
    const theta = plan.angle * Math.PI / 180;
    const size = Math.max(0.02, plan.impactorDiameter / 2 / plan.R);
    view.impactor.scale.setScalar(size);
    if (t < 0) {
        const along = -t / (APPROACH_SECONDS / PLAYBACK_SECONDS) * 6;   // scene units from the target
        view.impactor.visible = true;
        view.impactor.position.copy(prep.travel).multiplyScalar(-along * Math.cos(theta));
        view.impactor.position.y = along * Math.sin(theta) + size;
    } else {
        view.impactor.visible = false;
    }

    // Flash: the first instants after contact
    const flashT = t / (0.05 * plan.tEx);
    const glow = t >= 0 ? Math.max(0, 1 - flashT) : 0;
    view.flash.visible = glow > 0;
    view.flash.scale.setScalar(0.4 + 2.2 * glow);
    view.flash.position.set(0, 0.1, 0);
    view.flashLight.intensity = 40 * glow;

    // Ejecta
    const p = view.particles.geometry.attributes.position;
    for (let i = 0; i < prep.ejecta.length; i++) {
        const e = prep.ejecta[i];
        const tau = t - e.t0;
        if (tau <= 0 || tau >= e.flight) {
            p.setXYZ(i, 0, -1000, 0);     // not launched yet, or landed (now part of the blanket)
            continue;
        }
        const reach = (e.x + e.vh * tau) / plan.R;
        const height = (e.vz * tau - 0.5 * plan.g * tau * tau) / plan.R;
        p.setXYZ(i, e.dir.x * reach, height, e.dir.z * reach);
    }
    p.needsUpdate = true;

    document.getElementById('anim-clock').textContent = t < 0 ? 'Before contact' : `t = ${formatSeconds(t)}`;
    document.getElementById('anim-phase').textContent = phaseAt(plan, t, prep.end);
    document.getElementById('anim-slider').value = Math.round((state.progress + APPROACH_SECONDS / PLAYBACK_SECONDS) /
        (1 + APPROACH_SECONDS / PLAYBACK_SECONDS) * 1000);
}

function tick(now) {
    if (state.playing) {
        // The first frame has no previous one, and a background tab pauses
        // frames: neither should jump the playback ahead
        const dt = state.last ? Math.min(0.25, (now - state.last) / 1000) : 0;
        state.progress = Math.min(1, state.progress + dt / PLAYBACK_SECONDS);
        if (state.progress >= 1) setPlaying(false);
        draw();
    }
    state.last = now;
    if (!view.section.classList.contains('hidden')) {     // no GPU work while hidden
        view.controls.update();
        view.renderer.render(view.scene, view.camera);
    }
    requestAnimationFrame(tick);
}

function setPlaying(playing) {
    state.playing = playing;
    document.getElementById('anim-play').textContent = playing ? '❚❚ Pause' : '▶ Play';
}

function wireControls() {
    document.getElementById('anim-play').addEventListener('click', () => {
        if (state.progress >= 1) state.progress = -APPROACH_SECONDS / PLAYBACK_SECONDS;
        setPlaying(!state.playing);
    });
    document.getElementById('anim-replay').addEventListener('click', () => {
        state.progress = -APPROACH_SECONDS / PLAYBACK_SECONDS;
        setPlaying(true);
    });
    document.getElementById('anim-slider').addEventListener('input', e => {
        setPlaying(false);
        const span = 1 + APPROACH_SECONDS / PLAYBACK_SECONDS;
        state.progress = e.target.value / 1000 * span - APPROACH_SECONDS / PLAYBACK_SECONDS;
        draw();
    });
}

function show(result, params) {
    const section = document.getElementById('section-animation');
    section.classList.remove('hidden');
    if (!view) {
        view = buildView(document.getElementById('anim-container'));
        view.section = section;
        wireControls();
        requestAnimationFrame(tick);
    }
    state.plan = impactPlan(result, params);
    state.prep = prepare(state.plan);
    state.progress = -APPROACH_SECONDS / PLAYBACK_SECONDS;
    document.getElementById('anim-summary').textContent =
        `Transient cavity ${formatLength(result.transient_crater_diameter)} → final crater ` +
        `${formatLength(result.crater_diameter)} in about ${formatSeconds(state.plan.tModified)}; ` +
        `the last ejecta in view lands after ${formatSeconds(state.prep.end)}.`;
    draw();
    setPlaying(true);
}

/** Hide the animation (a new run starts from an empty form). */
function hide() {
    window.__lunaImpactPending = null;
    document.getElementById('section-animation').classList.add('hidden');
    if (view) setPlaying(false);
}

window.LunaImpact = { show, hide, impactPlan };
// Results shown before this module loaded (a saved experiment opened directly)
if (window.__lunaImpactPending) {
    show(...window.__lunaImpactPending);
    window.__lunaImpactPending = null;
}
