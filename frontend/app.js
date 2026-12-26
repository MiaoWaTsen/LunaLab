/**
 * LunaLab — Shared JavaScript Utilities
 *
 * Common helpers used across all frontend pages:
 * API calls, toast notifications, formatting, etc.
 */

const API_BASE = '';  // same origin

// ---------------------------------------------------------------------------
// Authentication & Token helpers
// ---------------------------------------------------------------------------

function getAuthToken() {
    return localStorage.getItem('lunalab_token');
}

function setAuthToken(token) {
    if (token) {
        localStorage.setItem('lunalab_token', token);
    } else {
        localStorage.removeItem('lunalab_token');
    }
}

function getStoredUser() {
    try {
        const u = localStorage.getItem('lunalab_user');
        return u ? JSON.parse(u) : null;
    } catch (_) {
        return null;
    }
}

function setStoredUser(user) {
    if (user) {
        localStorage.setItem('lunalab_user', JSON.stringify(user));
    } else {
        localStorage.removeItem('lunalab_user');
    }
}

// ---------------------------------------------------------------------------
// Login guard — the lobby (/lobby) and the sign-in page are open to
// everyone; every other page needs a session.  The main page (/) is the
// front page for signed-in players: signed out, the lobby stands in for it
// (index.html sends you on), and signing in lands there.  Any other page
// asks you to sign in first, then brings you back.
// ---------------------------------------------------------------------------

const LOGIN_PATH = '/login';
// The front page, signed in: what LunaLab does, and the way to every tool
const MAIN_PATH = '/';
// The front page for visitors who are not signed in: a crater, a guess, and
// the way in (signed in, it sends you on to the main page)
const LOBBY_PATH = '/lobby';
// Your progress: your level, missions, runs and background jobs
const PROGRESS_PATH = '/home';
const PUBLIC_PATHS = new Set([LOBBY_PATH, LOGIN_PATH]);
// Where signing in lands anyway, or a front page with nothing to come back
// to, so no page to return to is kept for them
const LANDING_PATHS = new Set([MAIN_PATH, LOBBY_PATH]);

function isLoginPage() {
    return window.location.pathname === LOGIN_PATH;
}

function isPublicPage() {
    return PUBLIC_PATHS.has(window.location.pathname);
}

function currentPath() {
    return window.location.pathname + window.location.search + window.location.hash;
}

// Where signing in may return to: a page of this site, never another site.
// "//evil.example" and "/\evil.example" are other sites to a browser, so a
// path must start with one slash, and the parsed URL must stay on this origin.
function safeNextPath(next) {
    if (typeof next !== 'string' || !next.startsWith('/') || next.startsWith('//') || next.includes('\\')) {
        return null;
    }
    let url;
    try {
        url = new URL(next, window.location.origin);
    } catch (_) {
        return null;
    }
    if (url.origin !== window.location.origin || url.pathname === LOGIN_PATH) return null;
    return url.pathname + url.search + url.hash;
}

// The sign-in page, remembering where to come back to (not for the front
// pages: signing in lands on the main page anyway); register: open it on
// "Create Account"
function loginUrl(next, { register = false } = {}) {
    const params = new URLSearchParams();
    const path = safeNextPath(next);
    if (path && !LANDING_PATHS.has(new URL(path, window.location.origin).pathname)) params.set('next', path);
    if (register) params.set('tab', 'register');
    const query = params.toString();
    return query ? `${LOGIN_PATH}?${query}` : LOGIN_PATH;
}

// After signing in: the page that sent you (?next=), or the main page
function afterLoginPath() {
    return safeNextPath(new URLSearchParams(window.location.search).get('next')) || MAIN_PATH;
}

function redirectToLogin() {
    if (isLoginPage()) return;
    window.location.replace(loginUrl(currentPath()));
}

// Signed out on a page that needs an account (never signed in, or the
// session ran out).  The main page has the lobby, the signed-out front page,
// to stand in for it; any other page asks you to sign in and then brings
// you back.
function leaveSignedOutPage() {
    if (window.location.pathname === MAIN_PATH) window.location.replace(LOBBY_PATH);
    else redirectToLogin();
}

if (!isPublicPage() && !getAuthToken()) {
    leaveSignedOutPage();
}

// Signed out on the lobby, a link to a page that needs an account goes
// straight to the sign-in page (which then brings you on to it), rather
// than opening the page only to be turned away from it.  A click that opens
// a new tab is left alone: that tab is turned away and comes back the same way.
document.addEventListener('click', e => {
    if (getAuthToken() || !isPublicPage() || isLoginPage()) return;
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const link = e.target.closest?.('a[href]');
    if (!link || (link.target && link.target !== '_self') || link.hasAttribute('download')) return;
    const url = new URL(link.href, window.location.href);
    if (url.origin !== window.location.origin || PUBLIC_PATHS.has(url.pathname) || url.pathname.startsWith('/static/')) {
        return;
    }
    e.preventDefault();
    window.location.assign(loginUrl(url.pathname + url.search + url.hash));
});

// ---------------------------------------------------------------------------
// Visits: every page counts the visit, once a day per browser
// ---------------------------------------------------------------------------

// Counted here, on every page, and not only in the lobby that shows the
// number: signed in, the lobby sends you on to / before its own scripts
// run, so a count kept there missed everyone signed in.  The server also
// counts one address at most once every ten minutes (routers/visits.py).
const VISIT_DAY_KEY = 'lunalab_visit_day';
let _visitRequest = null;

function _visitToday() {
    return new Date().toLocaleDateString('en-CA');   // YYYY-MM-DD, local
}

/** Count this visit unless this browser was counted today.  Resolves to
 *  the total when it asked the server, otherwise to null. */
function countVisit() {
    if (_visitRequest) return _visitRequest;
    let counted = false;
    try { counted = localStorage.getItem(VISIT_DAY_KEY) === _visitToday(); } catch (_) { /* private window */ }
    _visitRequest = counted ? Promise.resolve(null) : fetch(`${API_BASE}/api/visits`, { method: 'POST' })
        .then(res => res.ok ? res.json() : Promise.reject(res.status))
        .then(data => {
            try { localStorage.setItem(VISIT_DAY_KEY, _visitToday()); } catch (_) { /* not remembered */ }
            return data.total;
        })
        .catch(() => null);   // not counted; the next page tries again
    return _visitRequest;
}

/** The visits so far, this one included (null if they cannot be fetched). */
function getVisitTotal() {
    return countVisit().then(total => total ?? fetch(`${API_BASE}/api/visits`)
        .then(res => res.ok ? res.json() : Promise.reject(res.status))
        .then(data => data.total)
        .catch(() => null));
}

countVisit();

// ---------------------------------------------------------------------------
// API helpers
// ---------------------------------------------------------------------------

// A thin bar at the top of the page while requests are in flight.  It waits
// a moment first, so quick requests (most of them) show nothing at all.
const NET_PROGRESS_DELAY_MS = 150;
let netRequests = 0;
let netTimer = null;

function netProgressBar() {
    let bar = document.getElementById('net-progress');
    if (!bar) {
        bar = document.createElement('div');
        bar.id = 'net-progress';
        bar.className = 'net-progress';
        bar.setAttribute('role', 'progressbar');
        bar.setAttribute('aria-label', 'Loading');
        document.body.appendChild(bar);
    }
    return bar;
}

function netStart() {
    if (++netRequests === 1) {
        netTimer = setTimeout(() => netProgressBar().classList.add('net-progress--active'), NET_PROGRESS_DELAY_MS);
    }
}

function netDone() {
    if (--netRequests === 0) {
        clearTimeout(netTimer);
        document.getElementById('net-progress')?.classList.remove('net-progress--active');
    }
}

// quiet: no activity bar, for background polling the user did not ask for
async function api(method, path, body = null, { quiet = false } = {}) {
    if (quiet) return apiRequest(method, path, body);
    netStart();
    try {
        return await apiRequest(method, path, body);
    } finally {
        netDone();
    }
}

async function apiRequest(method, path, body) {
    const headers = { 'Content-Type': 'application/json' };
    const token = getAuthToken();
    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
    }

    const opts = { method, headers };
    if (body) opts.body = JSON.stringify(body);

    const res = await fetch(`${API_BASE}${path}`, opts);

    // Session expired or revoked → sign in again, then back to this page
    // (from the main page, the lobby; see leaveSignedOutPage).  The lobby is
    // open to everyone: it only shows the way in again.
    // (login/register return 401 for bad credentials, so skip those)
    if (res.status === 401 && !path.startsWith('/api/auth/login') && !path.startsWith('/api/auth/register')) {
        setAuthToken(null);
        setStoredUser(null);
        if (!isPublicPage()) leaveSignedOutPage();
    }

    if (!res.ok) {
        let detail = `HTTP ${res.status}`;
        try {
            const err = await res.json();
            if (Array.isArray(err.detail)) {
                // FastAPI validation errors: [{loc: [..., field], msg}, ...]
                detail = err.detail.map(d => `${(d.loc || []).slice(-1)[0] ?? 'input'}: ${d.msg}`).join('; ');
            } else {
                detail = err.detail || JSON.stringify(err);
            }
        } catch (_) {}
        throw new Error(detail);
    }

    return res.json();
}

const apiGet    = (path, opts) => api('GET', path, null, opts);
const apiPost   = (path, body, opts) => api('POST', path, body, opts);
const apiDelete = (path, opts) => api('DELETE', path, null, opts);


// ---------------------------------------------------------------------------
// Toast notifications
// ---------------------------------------------------------------------------

function ensureToastContainer() {
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        container.className = 'toast-container';
        document.body.appendChild(container);
    }
    return container;
}

function showToast(message, type = 'success', duration = 3500) {
    const container = ensureToastContainer();
    const toast = document.createElement('div');
    toast.className = `toast toast--${type}`;
    toast.textContent = message;
    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateY(10px)';
        toast.style.transition = 'all 0.3s ease';
        setTimeout(() => toast.remove(), 300);
    }, duration);
}

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

const _SUPERSCRIPT = { '-': '⁻', 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹' };

// 3.23e+13 → "3.23 × 10¹³"
function formatScientific(n, decimals = 2) {
    const [mantissa, exp] = n.toExponential(decimals).split('e');
    const power = String(parseInt(exp, 10)).replace(/./g, c => _SUPERSCRIPT[c] ?? c);
    return `${mantissa} × 10${power}`;
}

function formatNumber(value, decimals = 2) {
    if (value === null || value === undefined) return '—';
    const n = Number(value);
    if (Number.isNaN(n)) return '—';

    if (Math.abs(n) >= 1e6) return formatScientific(n, decimals);
    if (Math.abs(n) < 0.01 && n !== 0) return formatScientific(n, decimals);

    return n.toLocaleString(undefined, {
        minimumFractionDigits: 0,
        maximumFractionDigits: decimals,
    });
}

function formatDate(isoString) {
    if (!isoString) return '—';
    const d = new Date(isoString);
    // In the interface language (i18n.js sets <html lang>), not the browser's
    return d.toLocaleDateString(document.documentElement.lang || undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    });
}

// Lengths in metres → "305 m" / "86.4 km"
function formatLength(metres) {
    if (metres === null || metres === undefined || Number.isNaN(Number(metres))) return '—';
    const m = Number(metres);
    if (Math.abs(m) >= 10_000) return formatNumber(m / 1000, 1) + ' km';
    if (Math.abs(m) >= 100) return formatNumber(m, 0) + ' m';
    return formatNumber(m, 2) + ' m';
}

function formatEnergy(joules) {
    if (joules >= 1e21) return formatScientific(joules) + ' J';
    if (joules >= 1e18) return (joules / 1e18).toFixed(2) + ' EJ';
    if (joules >= 1e15) return (joules / 1e15).toFixed(2) + ' PJ';
    if (joules >= 1e12) return (joules / 1e12).toFixed(2) + ' TJ';
    if (joules >= 1e9)  return (joules / 1e9).toFixed(2) + ' GJ';
    if (joules >= 1e6)  return (joules / 1e6).toFixed(2) + ' MJ';
    if (joules >= 1e3)  return (joules / 1e3).toFixed(2) + ' kJ';
    return joules.toFixed(2) + ' J';
}

// A figure such as "86.4 km" or "3.23 × 10¹³ m³", split into the number and
// its unit so the unit can be set smaller (.figure-unit in styles.css).
// Anything else ("—", "+1.6%", a place name) does not match.
const _FIGURE = /^(.*[\d⁰¹²³⁴⁵⁶⁷⁸⁹])\s+([A-Za-zµ]+(?:\/[A-Za-z]+)?[²³]?)$/;

function setFigure(el, text) {
    const m = _FIGURE.exec(String(text));
    if (!m) { el.textContent = text; return; }
    const unit = document.createElement('span');
    unit.className = 'figure-unit';
    unit.textContent = m[2];
    el.replaceChildren(m[1] + ' ', unit);
}

// The same, as HTML for a template string
function figureHtml(text) {
    const m = _FIGURE.exec(String(text));
    if (!m) return escapeHtml(text);
    return `${escapeHtml(m[1])} <span class="figure-unit">${escapeHtml(m[2])}</span>`;
}

// ---------------------------------------------------------------------------
// Plotly layout for charts on the white panel
// ---------------------------------------------------------------------------

const PLOTLY_FONT_FAMILY = "'Source Sans 3', 'Noto Sans TC', Helvetica, sans-serif";

/**
 * Chart colours.  Series take CHART_COLORS in this order, never cycled: the
 * order is what keeps neighbours apart for colour-blind readers.  Checked
 * on the white panel with a palette validator (OKLCH lightness band, chroma
 * floor, protan/deutan separation >= 8 between neighbours, a normal-vision
 * floor, and 3:1 contrast for every slot); the first three also pass with
 * every pair compared, for scatter plots.  The first is the site's orange
 * one step darker, so a thin line still clears 3:1 on white.
 */
const CHART_COLORS = ['#e06a1a', '#257de0', '#009e80', '#b57b00', '#d6568c', '#008a17', '#6a4ce2', '#e03a3c'];
const CHART_INK = '#212931';        // what was measured or is true: ink, as on paper
const CHART_CONTEXT = '#8a9097';    // what the data is read against (3.2:1 on white)
/** Magnitude in one hue, light to dark; the light end still clears 2:1 on white. */
const CHART_SEQUENTIAL = [[0, '#f0a066'], [0.4, '#e06a1a'], [0.75, '#b8520f'], [1, '#7a3306']];

const PLOTLY_LAYOUT_DEFAULTS = {
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor:  'rgba(0,0,0,0)',
    font: {
        family: PLOTLY_FONT_FAMILY,
        color:  '#5c636b',
        size:   12,
    },
    margin: { t: 40, r: 30, b: 50, l: 60 },
    // Plotly picks the toolbar's colours from the (transparent) paper and
    // comes out dark grey on white: set them
    modebar: { bgcolor: 'rgba(0,0,0,0)', color: '#8a9097', activecolor: '#a8480c' },
    // A trace given no colour takes the next of ours, not Plotly's blue and orange
    colorway: CHART_COLORS,
    // Plotly fills the hover box with the trace colour; our mid-tone orange,
    // blue and grey are too light for white text and too dark for black.
    // One dark box for every trace (the name beside it: styles.css).
    // Plotly does not pass layout.font.family on to the box: it is Arial
    hoverlabel: {
        bgcolor: '#212931',
        bordercolor: '#212931',
        font: { family: PLOTLY_FONT_FAMILY, color: '#ffffff' },
    },
    xaxis: {
        gridcolor:  'rgba(33, 41, 49, 0.08)',
        zerolinecolor: 'rgba(33, 41, 49, 0.25)',
        linecolor: 'rgba(33, 41, 49, 0.2)',
    },
    yaxis: {
        gridcolor:  'rgba(33, 41, 49, 0.08)',
        zerolinecolor: 'rgba(33, 41, 49, 0.25)',
        linecolor: 'rgba(33, 41, 49, 0.2)',
    },
};

/**
 * Lunar terrain colour scale anchored so that elevation 0 (undisturbed
 * surface) is always neutral regolith grey: cool shadowed tones below,
 * warm sunlit tones above.
 */
function terrainColorscale(field) {
    const zmin = Math.min(field.z_min, -1e-9);
    const zmax = Math.max(field.z_max, 1e-9);
    const zero = -zmin / (zmax - zmin);
    return [
        [0,                          '#16213a'],
        [zero * 0.45,                '#2c4670'],
        [zero * 0.85,                '#6b7f99'],
        [zero,                       '#a3a9b2'],
        [zero + (1 - zero) * 0.35,   '#cfc3a6'],
        [1,                          '#f3e2b3'],
    ];
}

const PLOTLY_CONFIG = {
    responsive: true,
    displayModeBar: true,
    modeBarButtonsToRemove: ['lasso2d', 'select2d'],
    displaylogo: false,
};

// Crater morphology classes returned by the API
const CRATER_TYPE_LABELS = {
    simple:  'Simple crater',
    complex: 'Complex crater',
    basin:   'Impact basin',
};
const CRATER_TYPE_HINTS = {
    simple:  'Bowl-shaped crater, depth ≈ 1/5 of diameter (lunar craters < ~15 km).',
    complex: 'Walls collapsed into a flat floor with a central peak (lunar craters > ~15 km).',
    basin:   'Multi-ring basin with an inner peak ring (lunar craters > ~300 km).',
};

// Comparison charts take the series colours in order
const COMPARISON_COLORS = CHART_COLORS;

/** The colour of series i: past the eighth it is grey, never a colour used again. */
function seriesColor(i) {
    return CHART_COLORS[i] || CHART_CONTEXT;
}

// ---------------------------------------------------------------------------
// Scientific Web Audio Engine (No external sound files required)
// ---------------------------------------------------------------------------

let _audioCtx = null;
let _soundEnabled = localStorage.getItem('lunalab_sound') !== 'false';

function isSoundEnabled() {
    return _soundEnabled;
}

function setSoundEnabled(enabled) {
    _soundEnabled = !!enabled;
    localStorage.setItem('lunalab_sound', _soundEnabled ? 'true' : 'false');
}

function playImpactSound(energyJoules = 1e12) {
    if (!_soundEnabled) return;
    try {
        const AudioCtxClass = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtxClass) return;
        if (!_audioCtx) _audioCtx = new AudioCtxClass();
        if (_audioCtx.state === 'suspended') _audioCtx.resume();

        const now = _audioCtx.currentTime;
        const dur = Math.min(2.8, Math.max(1.0, Math.log10(energyJoules + 1) * 0.15));

        // 1. Sub-bass seismic oscillator
        const osc = _audioCtx.createOscillator();
        const oscGain = _audioCtx.createGain();
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(140, now);
        osc.frequency.exponentialRampToValueAtTime(32, now + dur);

        oscGain.gain.setValueAtTime(0.4, now);
        oscGain.gain.exponentialRampToValueAtTime(0.001, now + dur);

        osc.connect(oscGain);
        oscGain.connect(_audioCtx.destination);
        osc.start(now);
        osc.stop(now + dur);

        // 2. White noise cratering blast burst
        const bufferSize = _audioCtx.sampleRate * 0.6;
        const buffer = _audioCtx.createBuffer(1, bufferSize, _audioCtx.sampleRate);
        const output = buffer.getChannelData(0);
        for (let i = 0; i < bufferSize; i++) {
            output[i] = Math.random() * 2 - 1;
        }

        const whiteNoise = _audioCtx.createBufferSource();
        whiteNoise.buffer = buffer;

        const filter = _audioCtx.createBiquadFilter();
        filter.type = 'lowpass';
        filter.frequency.setValueAtTime(800, now);
        filter.frequency.exponentialRampToValueAtTime(100, now + 0.6);

        const noiseGain = _audioCtx.createGain();
        noiseGain.gain.setValueAtTime(0.35, now);
        noiseGain.gain.exponentialRampToValueAtTime(0.001, now + 0.6);

        whiteNoise.connect(filter);
        filter.connect(noiseGain);
        noiseGain.connect(_audioCtx.destination);

        whiteNoise.start(now);
        whiteNoise.stop(now + 0.6);
    } catch (e) {
        console.warn('Audio playback not allowed or failed:', e);
    }
}

function triggerScreenShake() {
    document.body.classList.add('screen-shake');
    setTimeout(() => document.body.classList.remove('screen-shake'), 450);
}

// ---------------------------------------------------------------------------
// The sign-in page's form, and the user in the navbar
// ---------------------------------------------------------------------------

let _currentAuthTab = 'login';
function switchAuthTab(tab) {
    _currentAuthTab = tab;
    const btnLogin = document.getElementById('tab-btn-login');
    const btnReg = document.getElementById('tab-btn-register');
    const submitBtn = document.getElementById('auth-submit-btn');
    const err = document.getElementById('auth-error');
    if (err) err.classList.add('hidden');
    // New passwords need 8 characters (backend/schemas.py); signing in does
    // not, so accounts made when the minimum was 4 can still sign in
    const password = document.getElementById('auth-password');
    if (password) {
        if (tab === 'register') password.minLength = 8;
        else password.removeAttribute('minlength');
    }

    if (tab === 'login') {
        if (btnLogin) btnLogin.classList.add('active');
        if (btnReg) btnReg.classList.remove('active');
        if (submitBtn) submitBtn.textContent = 'Sign In';
    } else {
        if (btnReg) btnReg.classList.add('active');
        if (btnLogin) btnLogin.classList.remove('active');
        if (submitBtn) submitBtn.textContent = 'Create Account';
    }
}

async function handleAuthSubmit(e) {
    e.preventDefault();
    const username = document.getElementById('auth-username').value.trim();
    const password = document.getElementById('auth-password').value;
    const errEl = document.getElementById('auth-error');
    const btn = document.getElementById('auth-submit-btn');

    errEl.classList.add('hidden');
    btn.disabled = true;
    btn.textContent = 'Authenticating…';

    try {
        const endpoint = _currentAuthTab === 'login' ? '/api/auth/login' : '/api/auth/register';
        const res = await apiPost(endpoint, { username, password });

        setAuthToken(res.token);
        setStoredUser(res.user);
        window.location.replace(afterLoginPath());
    } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove('hidden');
    } finally {
        btn.disabled = false;
        btn.textContent = _currentAuthTab === 'login' ? 'Sign In' : 'Create Account';
    }
}

async function logoutCommander() {
    try {
        await apiPost('/api/auth/logout', {});
    } catch (_) {}
    setAuthToken(null);
    setStoredUser(null);
    // The lobby is open without an account, so that is where you are left
    window.location.replace(LOBBY_PATH);
}

function escapeHtml(str) {
    return String(str ?? '').replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[c]);
}

function updateNavUser() {
    const user = getStoredUser();
    // The name in the corner goes to the front page: the main page signed
    // in, else the lobby
    document.querySelector('.navbar__brand')?.setAttribute('href', user ? MAIN_PATH : LOBBY_PATH);
    const container = document.getElementById('nav-user-slot');
    if (!container) return;

    if (user) {
        // The badge opens a menu, like the navbar's groups: the user's own
        // pages (My progress; History, and Compare under it) and Logout
        const here = window.location.pathname;
        const onProgress = here === PROGRESS_PATH;
        const onHistory = here === '/history' || here === '/compare';
        container.innerHTML = `
            <div class="navbar__group navbar__group--user">
                <button type="button" class="user-badge navbar__group-btn${onProgress || onHistory ? ' navbar__group-btn--active' : ''}"
                        aria-expanded="false" aria-controls="nav-user" title="${escapeHtml(user.rank_title)}">
                    <span class="user-badge__name" translate="no">${escapeHtml(user.username)}</span>
                    <span class="user-badge__rank">Lv.${user.level}</span>
                    <span class="user-badge__xp">${user.xp} XP</span>
                    <span class="navbar__chevron" aria-hidden="true"></span>
                </button>
                <ul class="navbar__menu navbar__menu--end" id="nav-user">
                    <li><a href="${PROGRESS_PATH}" class="navbar__link${onProgress ? ' navbar__link--active' : ''}"${onProgress ? ' aria-current="page"' : ''}>My progress</a></li>
                    <li><a href="/history" class="navbar__link${onHistory ? ' navbar__link--active' : ''}"${onHistory ? ' aria-current="page"' : ''}>History</a></li>
                    <li><button type="button" class="navbar__link" onclick="logoutCommander()">Logout</button></li>
                </ul>
            </div>
        `;
    } else {
        // Signed out (the lobby): two ways in, each to the sign-in page
        container.innerHTML = `
            <div class="nav-auth">
                <a href="${escapeHtml(loginUrl(currentPath()))}" class="nav-auth__signin">Sign in</a>
                <a href="${escapeHtml(loginUrl(currentPath(), { register: true }))}" class="nav-auth__signup">Sign up</a>
            </div>
        `;
    }
    // The phone Menu button names the current page, which may be in here
    document.dispatchEvent(new CustomEvent('lunalab:navuser'));
}

// On narrow screens the links collapse into a menu under a button that names
// the current page.  The button is added here, so the pages' markup (and the
// no-JavaScript fallback, a scrolling strip) stays as it is.
function setupNavMenu() {
    const nav = document.querySelector('.navbar');
    const links = nav?.querySelector('.navbar__links');
    if (!links) return;
    links.id = links.id || 'navbar-links';

    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'navbar__toggle';
    toggle.setAttribute('aria-controls', links.id);
    toggle.setAttribute('aria-expanded', 'false');
    toggle.title = 'Menu';
    // The label repeats the active link, which i18n.js translates: copy it,
    // and copy it again when the language changes, rather than translate twice.
    // On a page that is none of the links (the lobby) it says Menu, translated here
    toggle.innerHTML = '<span class="navbar__toggle-bars" aria-hidden="true"></span>'
        + '<span class="navbar__toggle-label" translate="no"></span>';
    const label = toggle.querySelector('.navbar__toggle-label');
    // The current page may also be in the user menu (My progress, History)
    const syncLabel = () => {
        label.textContent = nav.querySelector('.navbar__link--active')?.textContent.trim()
            || (window.LunaI18n?.t('Menu') ?? 'Menu');
    };
    syncLabel();
    document.addEventListener('lunalab:navuser', syncLabel);
    document.addEventListener('lunalab:languagechange', syncLabel);
    window.LunaI18n?.ready.then(syncLabel);
    links.before(toggle);
    nav.classList.add('navbar--js');

    const setOpen = open => {
        nav.classList.toggle('navbar--open', open);
        toggle.setAttribute('aria-expanded', String(open));
    };
    toggle.addEventListener('click', () => setOpen(!nav.classList.contains('navbar--open')));
    document.addEventListener('click', e => {
        if (!nav.contains(e.target)) setOpen(false);
    });
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && nav.classList.contains('navbar--open')) {
            setOpen(false);
            toggle.focus();
        }
    });
}

// The navbar's groups (Impact, Reverse) and the user badge open a menu: on
// hover with a mouse, on a tap, and on keyboard focus.  On a phone the two
// groups sit inside the Menu panel as plain headed lists instead; the user
// badge stays a dropdown everywhere.
const NAV_PANEL_QUERY = window.matchMedia('(max-width: 860px)');
const NAV_CLOSE_DELAY = 220;     // ms: room to cross from the label to its menu

function setupNavDropdowns() {
    const nav = document.querySelector('.navbar');
    if (!nav) return;
    let closeTimer = null;
    let quietFocus = false;      // focus handed back by Escape: do not reopen

    const groups = () => nav.querySelectorAll('.navbar__group');
    // In the phone panel the groups are lists, not dropdowns
    const isDropdown = group => !(NAV_PANEL_QUERY.matches && nav.classList.contains('navbar--js')
                                  && group.closest('.navbar__links'));
    const setOpen = (group, open) => {
        group.classList.toggle('is-open', open);
        group.querySelector('.navbar__group-btn')?.setAttribute('aria-expanded', String(open));
        if (!open) delete group.dataset.openedBy;
    };
    const closeOthers = keep => groups().forEach(g => { if (g !== keep) setOpen(g, false); });
    const open = (group, by) => {
        clearTimeout(closeTimer);
        closeOthers(group);
        if (!group.classList.contains('is-open')) group.dataset.openedBy = by;
        setOpen(group, true);
    };

    nav.addEventListener('pointerover', e => {
        if (e.pointerType !== 'mouse') return;
        const group = e.target.closest('.navbar__group');
        if (group && isDropdown(group)) open(group, 'hover');
        else if (group) clearTimeout(closeTimer);
    });
    nav.addEventListener('pointerout', e => {
        if (e.pointerType !== 'mouse') return;
        const group = e.target.closest('.navbar__group');
        if (!group || group.contains(e.relatedTarget) || !isDropdown(group)) return;
        clearTimeout(closeTimer);
        closeTimer = setTimeout(() => setOpen(group, false), NAV_CLOSE_DELAY);
    });
    nav.addEventListener('click', e => {
        const button = e.target.closest('.navbar__group-btn');
        if (!button) return;
        const group = button.closest('.navbar__group');
        if (!isDropdown(group)) return;
        if (!group.classList.contains('is-open')) { open(group, 'click'); return; }
        // Opened by the mouse passing over it: a click there means "yes, this
        // one", not "close it".  From the keyboard: step into the menu
        if (group.dataset.openedBy === 'hover') return;
        if (e.detail === 0 && group.dataset.openedBy === 'focus') {
            group.querySelector('.navbar__menu a, .navbar__menu button')?.focus();
            return;
        }
        setOpen(group, false);
    });
    nav.addEventListener('focusin', e => {
        const group = e.target.closest('.navbar__group');
        if (quietFocus) return;
        if (group && isDropdown(group) && e.target.matches('.navbar__group-btn') && e.target.matches(':focus-visible')) {
            open(group, 'focus');
        }
    });
    nav.addEventListener('focusout', e => {
        const group = e.target.closest('.navbar__group');
        if (group && !group.contains(e.relatedTarget)) setOpen(group, false);
    });
    document.addEventListener('click', e => {
        if (!e.target.closest?.('.navbar__group')) groups().forEach(g => setOpen(g, false));
    });
    document.addEventListener('keydown', e => {
        if (e.key !== 'Escape') return;
        const group = nav.querySelector('.navbar__group.is-open');
        if (!group) return;
        setOpen(group, false);
        quietFocus = true;
        group.querySelector('.navbar__group-btn')?.focus({ preventScroll: true });
        quietFocus = false;
        e.stopPropagation();
    }, true);
    // Leaving the phone layout with a group open (rotating a tablet)
    NAV_PANEL_QUERY.addEventListener?.('change', () => groups().forEach(g => setOpen(g, false)));
}

// Check and sync user status on load
document.addEventListener('DOMContentLoaded', async () => {
    setupNavMenu();
    setupNavDropdowns();

    // Inject nav slot if not already present in .navbar__inner
    const navInner = document.querySelector('.navbar__inner');
    if (navInner && !document.getElementById('nav-user-slot')) {
        const slot = document.createElement('div');
        slot.id = 'nav-user-slot';
        slot.style.display = 'flex';
        slot.style.alignItems = 'center';
        slot.style.gap = '8px';
        slot.style.marginLeft = 'auto';
        navInner.appendChild(slot);
        // The language button (i18n.js) sits just left of the user badge
        const languageButton = navInner.querySelector('.lang-select');
        if (languageButton) {
            navInner.insertBefore(languageButton, slot);
            slot.style.marginLeft = '0';
        }
    }

    // Show the signed-in user at once from the last known profile, so the
    // navbar does not change shape when the check below returns
    updateNavUser();

    // Verify token with backend
    const token = getAuthToken();
    if (token) {
        try {
            const me = await apiGet('/api/auth/me');
            setStoredUser(me);
            if (isLoginPage()) {
                window.location.replace(afterLoginPath());
                return;
            }
        } catch (_) {
            // A 401 has already cleared the token and redirected (see api()).
            // Anything else — a dropped connection, or this request being
            // aborted because the user navigated away — says nothing about the
            // session, so keep the user signed in.  (Clearing here logged
            // people out whenever they clicked a link while this was in flight.)
        }
    }
    updateNavUser();
});

