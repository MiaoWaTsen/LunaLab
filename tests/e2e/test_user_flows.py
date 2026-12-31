"""
End-to-end tests: real browser against a real server.

Covers the Q2 flows from the test plan — login lobby redirect, running a
simulation from a preset, session expiry, and the challenge loop.

Skipped automatically when Playwright or a Chromium browser is unavailable,
so the unit suite still runs anywhere.  Run just these with:

    pytest tests/e2e -v
"""

import datetime
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    port = _free_port()
    db = tmp_path_factory.mktemp("e2e") / "e2e.db"
    # The unit tests run jobs by hand (conftest turns the worker off); here the
    # real worker thread runs them, as in production
    env = dict(os.environ, LUNALAB_DB_PATH=str(db), LUNALAB_JOB_WORKER="1")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.api:app", "--port", str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    yield {"base": base, "db": str(db)}
    proc.terminate()
    proc.wait(timeout=5)


@pytest.fixture(scope="module")
def browser():
    with playwright_sync.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:
            if not os.path.exists(MAC_CHROME):
                pytest.skip("No Chromium available (run `playwright install chromium`)")
            b = p.chromium.launch(executable_path=MAC_CHROME)
        yield b
        b.close()


# Pages pull Plotly (a parser-blocking <head> script), three.js and fonts from
# public CDNs.  A slow CDN made these tests flaky: Page.goto timed out after
# 30 s waiting for the page to load (seen in 1 of ~12 full runs).  The flows
# under test never depend on what those libraries draw, so the browser gets a
# no-op Plotly and the other CDN requests are dropped: no network, no flake.
EXTERNAL_CDN = re.compile(r"https://(cdn\.plot\.ly|cdn\.jsdelivr\.net|fonts\.googleapis\.com|fonts\.gstatic\.com)/")
PLOTLY_STUB = "window.Plotly = { newPlot: () => Promise.resolve() };"


def _offline_cdn(route):
    if "cdn.plot.ly" in route.request.url:
        route.fulfill(status=200, content_type="application/javascript", body=PLOTLY_STUB)
    else:
        route.abort()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    pg = ctx.new_page()
    pg.set_default_navigation_timeout(60_000)
    pg.set_default_timeout(30_000)
    yield pg
    ctx.close()


def goto(page, url):
    page.goto(url, wait_until="domcontentloaded")


def wait_url(page, pattern):
    page.wait_for_url(pattern, wait_until="domcontentloaded")


def register(page, base, open_login=True):
    username = f"e2e-{uuid.uuid4().hex[:8]}"
    if open_login:
        goto(page, f"{base}/login")
    page.click("#tab-btn-register")
    page.fill("#auth-username", username)
    page.fill("#auth-password", "pass1234")
    page.click("#auth-submit-btn")
    return username


def test_the_lobby_is_open_without_an_account(page, server):
    """Signed out, the main page sends you on to the lobby, which anyone can
    read; its navbar offers a way in and a way to sign up, and signing in
    from it lands on the main page."""
    base = server["base"]
    errors = _collect_errors(page)
    page.goto(f"{base}/", wait_until="commit")
    wait_url(page, f"{base}/lobby")
    page.wait_for_selector(".nav-auth__signup")
    page.wait_for_load_state("networkidle")
    assert page.url == f"{base}/lobby"
    assert page.get_attribute(".navbar__brand", "href") == "/lobby"
    assert page.get_attribute(".nav-auth__signin", "href") == "/login"
    page.click(".nav-auth__signup")
    wait_url(page, f"{base}/login?tab=register")
    page.wait_for_selector("#tab-btn-register.active")
    # The name on the sign-in page goes back to the lobby
    page.click(".login__brand")
    wait_url(page, f"{base}/lobby")
    page.click(".nav-auth__signin")
    wait_url(page, f"{base}/login")
    register(page, base, open_login=False)
    wait_url(page, f"{base}/")
    page.wait_for_selector(".user-badge")
    assert errors == []


def test_the_guest_lobby_asks_about_tycho_and_answers_any_guess(page, server):
    """
    /lobby, open without an account: Tycho circled on the full Moon, and a
    guess at the rock that made it.  Any guess opens the answer, marks the
    right size and adds a note on the Moon, which stays where it was; you can
    guess again.  The way in is signing up or signing in.
    """
    base = server["base"]
    errors = _collect_errors(page)
    goto(page, f"{base}/lobby")
    page.wait_for_selector(".nav-auth__signup")
    page.wait_for_load_state("networkidle")
    assert page.url == f"{base}/lobby"
    assert page.text_content(".hall-question") == "How big was the rock that made it?"
    assert page.is_hidden(".hall-answer__body")
    # The answer's note is not on the Moon yet, not even for a screen reader
    answer_note = "getComputedStyle(document.querySelector('.hall-note--answer')).visibility"
    assert page.evaluate(answer_note) == "hidden"
    loop = page.locator(".hall-pen").bounding_box()

    page.click(".hall-guess[data-km='40']")
    page.wait_for_selector(".hall-answer__body", state="visible")
    assert page.is_visible("[data-verdict='smaller']")
    assert page.is_hidden("[data-verdict='right']") and page.is_hidden("[data-verdict='bigger']")
    assert page.get_attribute(".hall-guess[data-km='40']", "aria-pressed") == "true"
    assert "is-right" in page.get_attribute(".hall-guess[data-km='5']", "class").split()
    assert "is-right" not in page.get_attribute(".hall-guess[data-km='40']", "class").split()
    page.wait_for_function(f"{answer_note} === 'visible'")
    # The answer made the page taller; the Moon did not move
    assert page.locator(".hall-pen").bounding_box() == loop

    page.click(".hall-guess[data-km='0.5']")
    assert page.is_visible("[data-verdict='bigger']") and page.is_hidden("[data-verdict='smaller']")
    page.click(".hall-guess[data-km='5']")
    assert page.is_visible("[data-verdict='right']") and page.is_hidden("[data-verdict='bigger']")
    assert page.get_attribute(".hall-guess[data-km='0.5']", "aria-pressed") == "false"

    # The way in, with no page to come back to
    assert page.get_attribute("#hall-signin", "href") == "/login"
    assert page.get_attribute(".nav-auth__signin", "href") == "/login"
    page.click("#hall-signup")
    wait_url(page, f"{base}/login?tab=register")
    page.wait_for_selector("#tab-btn-register.active")
    assert errors == []


def test_a_feature_in_the_guest_lobby_asks_you_to_sign_in_then_opens(page, server):
    """Straight to the sign-in page, without opening the feature first, and on to it after."""
    base = server["base"]
    goto(page, f"{base}/lobby")
    page.wait_for_selector(".nav-auth")
    opened = []
    page.on("framenavigated", lambda frame: frame == page.main_frame and opened.append(frame.url))
    page.locator("[aria-controls='nav-impact']").hover()
    page.click("#nav-impact a[href='/moon']")
    wait_url(page, f"{base}/login?next=%2Fmoon")
    assert f"{base}/moon" not in opened
    register(page, base, open_login=False)
    wait_url(page, f"{base}/moon")


@pytest.mark.parametrize("language", ["en", "zh-TW"])
@pytest.mark.parametrize("width,height", [(1920, 1080), (1440, 900), (1280, 800), (1100, 800),
                                          (1280, 1024), (1100, 900), (1024, 768), (390, 844)])
def test_the_guest_lobby_keeps_tycho_on_screen_and_clear_of_the_text(browser, server, width, height, language):
    """At any window: no sideways scroll, Tycho's loop and notes inside the
    window, and the Moon never under the question (beside it on wide
    windows, above it on narrow ones).  The squarish windows (1280 x 1024,
    1100 x 900) make the Moon largest for their width, and the Chinese
    answer note is the widest."""
    ctx = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
    ctx.add_init_script(f"localStorage.setItem('lunalab_lang', '{language}')")
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    page = ctx.new_page()
    try:
        goto(page, f"{server['base']}/lobby")
        page.wait_for_function("document.querySelector('.hall-moon img').complete")
        page.click(".hall-guess[data-km='5']")
        r = page.evaluate("""() => {
            const rect = sel => document.querySelector(sel).getBoundingClientRect().toJSON();
            return { scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth,
                     loop: rect('.hall-pen'), name: rect('.hall-note--name'), size: rect('.hall-note--size'),
                     answer: rect('.hall-note--answer'), frame: rect('.hall-moon__frame'),
                     moon: rect('.hall-moon'), text: rect('.hall-text__inner') };
        }""")
        assert r["scroll"] == r["client"]
        for part in ("loop", "name", "size", "answer"):
            box = r[part]
            assert box["left"] >= 0 and box["right"] <= width, (part, box)
            assert box["top"] >= r["moon"]["top"] and box["bottom"] <= r["moon"]["bottom"], (part, box)
        if width >= 1100:
            assert r["frame"]["left"] >= r["text"]["right"]
        else:
            assert r["moon"]["bottom"] <= r["text"]["top"]
    finally:
        ctx.close()


def test_the_guest_lobby_holds_still_for_reduced_motion(browser, server):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    page = ctx.new_page()
    try:
        goto(page, f"{server['base']}/lobby")
        page.wait_for_load_state("load")
        # The loop already drawn, the notes already there; the answer's note
        # still waits for a guess, then is simply there
        assert page.evaluate("getComputedStyle(document.querySelector('.hall-pen')).strokeDashoffset") == "0px"
        assert page.evaluate("getComputedStyle(document.querySelector('.hall-note--name')).opacity") == "1"
        assert page.evaluate("getComputedStyle(document.querySelector('.hall-moon__frame img')).animationName") == "none"
        assert page.evaluate("getComputedStyle(document.querySelector('.hall-note--answer')).visibility") == "hidden"
        page.click(".hall-guess[data-km='0.5']")
        # styles.css's reduced motion leaves a transition of 0.01 ms: the note
        # is in place a frame later, without its animation
        page.wait_for_function("""() => {
            const cs = getComputedStyle(document.querySelector('.hall-note--answer'));
            return cs.opacity === '1' && cs.visibility === 'visible' && cs.animationName === 'none';
        }""", timeout=2000)
    finally:
        ctx.close()


def _visits_so_far(base):
    """The server's total, read straight from the API (no browser, no routing)."""
    with urllib.request.urlopen(f"{base}/api/visits") as res:
        return json.load(res)["total"]


def test_the_guest_lobby_shows_the_visits_so_far(browser, server):
    """Six tiles with the server's total, and the total in words for a screen
    reader; with reduced motion the tiles simply show it."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    page = ctx.new_page()
    errors = _collect_errors(page)
    try:
        goto(page, f"{server['base']}/lobby")
        page.wait_for_selector("#hall-visits", state="visible")
        total = _visits_so_far(server["base"])
        assert total >= 1          # this visit, or one from the same address minutes ago
        assert page.text_content("#hall-visits-sr") == f"Visits: {total}"
        assert "".join(page.locator(".flip-tile").all_text_contents()) == f"{total:06d}"
        assert errors == []
    finally:
        ctx.close()


# Counts the page's /api/visits fetches once each has settled and every
# callback on it has run (the count goes up in a task of its own, after
# them), so a test knows the lobby has dealt with one answer before it moves
# on.  A message and not a timer: the page's timers wait for the test's clock.
COUNT_VISIT_FETCHES = """
(() => {
    window.__visitFetchesDone = 0;
    const settled = new MessageChannel();
    settled.port1.onmessage = () => { window.__visitFetchesDone += 1; };
    const fetchFirst = window.fetch;
    window.fetch = function (input, init) {
        const request = fetchFirst.call(this, input, init);
        if (String(input).includes('/api/visits')) {
            const done = () => settled.port2.postMessage(null);
            request.then(done, done);
        }
        return request;
    };
})();
"""

# What the browser does when you come back to the tab, when the network comes
# back, and when you go off to another tab
BACK_IN_THE_TAB = "delete document.visibilityState; document.dispatchEvent(new Event('visibilitychange'))"
NETWORK_BACK = "window.dispatchEvent(new Event('online'))"
OFF_TO_ANOTHER_TAB = ("Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'});"
                      " document.dispatchEvent(new Event('visibilitychange'))")

# The page's clock starts here and stands still: a timed retry comes only
# when a test moves the clock on, never at a moment the test did not choose
PAGE_CLOCK_START = datetime.datetime(2026, 12, 28, 12, 0)


class _VisitsOutOfReach:
    """Stands between the lobby and /api/visits: notes each request's method,
    and lets it through only once the network is back."""

    def __init__(self):
        self.back = False
        self.asked = []

    def __call__(self, route):
        self.asked.append(route.request.method)
        if self.back:
            route.continue_()
        else:
            route.abort()


def _wait_for_visit_fetches(page, done):
    page.wait_for_function(f"window.__visitFetchesDone >= {done}", timeout=5000)


@pytest.fixture
def lobby_without_visits(browser, server):
    """The lobby, signed out, with /api/visits out of reach and the page's
    clock stopped, once app.js has tried to count the visit and the lobby has
    asked for the total, both in vain.  Yields the page, the stand-in for
    /api/visits and the page's uncaught errors."""
    visits = _VisitsOutOfReach()
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    ctx.route("**/api/visits", visits)
    ctx.add_init_script(COUNT_VISIT_FETCHES)
    ctx.clock.install(time=PAGE_CLOCK_START)
    ctx.clock.pause_at(PAGE_CLOCK_START)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    goto(page, f"{server['base']}/lobby")
    _wait_for_visit_fetches(page, 2)
    yield page, visits, errors
    ctx.close()


def test_the_guest_lobby_asks_again_when_the_network_or_you_come_back(lobby_without_visits, server):
    """
    No total, no counter; but the lobby asks again when the network comes
    back or you come back to the tab, so a tab whose first try failed (opened
    offline, or while the server was between deploys) does not go without it
    for good.  One request at a time, and none once the number is up.
    """
    page, visits, errors = lobby_without_visits
    assert visits.asked == ["POST", "GET"]
    assert page.is_hidden("#hall-visits")

    # Back in the tab, the server still out of reach: asked again, still hidden
    page.evaluate(BACK_IN_THE_TAB)
    _wait_for_visit_fetches(page, 3)
    assert visits.asked == ["POST", "GET", "GET"]
    assert page.is_hidden("#hall-visits")

    # Two reasons at once: one request
    page.evaluate(f"{NETWORK_BACK}; {BACK_IN_THE_TAB}")
    _wait_for_visit_fetches(page, 4)
    assert visits.asked == ["POST", "GET", "GET", "GET"]

    # The network is back: the total comes in and the tiles show it
    visits.back = True
    page.evaluate(NETWORK_BACK)
    page.wait_for_selector("#hall-visits", state="visible")
    total = _visits_so_far(server["base"])
    assert page.text_content("#hall-visits-sr") == f"Visits: {total}"
    assert "".join(page.locator(".flip-tile").all_text_contents()) == f"{total:06d}"

    # Up: nothing more to ask, on a timer or otherwise
    page.evaluate(f"{NETWORK_BACK}; {BACK_IN_THE_TAB}")
    page.clock.run_for(10 * 60_000)
    page.wait_for_timeout(300)
    assert visits.asked == ["POST", "GET", "GET", "GET", "GET"], "asked again after the total was shown"
    assert errors == []


def test_the_guest_lobby_tries_again_on_a_timer_while_you_look(lobby_without_visits, server):
    """
    After a failed try the lobby tries three more times, 5, 15 and 45
    seconds apart, and then waits for a reason.  The network or you coming
    back starts the three tries afresh and drops the one that was waiting;
    off in another tab, a try waits for you to come back.
    """
    page, visits, errors = lobby_without_visits

    def asked_now(asked):
        """The requests so far are these, and no other comes a moment later."""
        _wait_for_visit_fetches(page, len(asked))
        page.wait_for_timeout(200)
        assert visits.asked == asked

    def after(ms, asked):
        """Move the page's clock on by ms; the requests so far are then these."""
        page.clock.run_for(ms)
        asked_now(asked)

    first = ["POST", "GET"]
    after(4_999, first)
    after(1, first + ["GET"])
    after(15_000, first + ["GET"] * 2)
    after(45_000, first + ["GET"] * 3)
    after(10 * 60_000, first + ["GET"] * 3)        # and then no more on the timer

    # Back in the tab: asked at once, and the three tries start afresh...
    page.evaluate(BACK_IN_THE_TAB)
    asked_now(first + ["GET"] * 4)
    after(2_000, first + ["GET"] * 4)
    # ...though another reason 2 s on drops the try that was waiting
    page.evaluate(NETWORK_BACK)
    asked_now(first + ["GET"] * 5)
    after(3_000, first + ["GET"] * 5)              # the dropped try would have come now
    after(2_000, first + ["GET"] * 6)              # 5 s after the latest failed try

    # Off in another tab, the next try (15 s on) waits for you...
    page.evaluate(OFF_TO_ANOTHER_TAB)
    after(15_000, first + ["GET"] * 6)
    # ...and once you are back it asks at once, then on its timer again
    page.evaluate(BACK_IN_THE_TAB)
    asked_now(first + ["GET"] * 7)
    visits.back = True
    after(5_000, first + ["GET"] * 8)
    page.wait_for_selector("#hall-visits", state="visible")
    total = _visits_so_far(server["base"])
    assert "".join(page.locator(".flip-tile").all_text_contents()) == f"{total:06d}"

    # Up: the timer asks no more
    after(10 * 60_000, first + ["GET"] * 8)
    assert errors == []


def test_a_page_opened_signed_out_returns_there_after_signing_in(page, server):
    base = server["base"]
    goto(page, f"{base}/history")
    wait_url(page, f"{base}/login?next=%2Fhistory")
    register(page, base, open_login=False)
    wait_url(page, f"{base}/history")


def test_logging_out_leaves_you_in_the_open_lobby(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/history")
    page.locator(".user-badge").hover()
    page.click("#nav-user button:has-text('Logout')")
    wait_url(page, f"{base}/lobby")
    page.wait_for_selector(".nav-auth__signin")
    assert page.evaluate("localStorage.getItem('lunalab_token')") is None


def test_tycho_preset_produces_complex_crater(page, server):
    base = server["base"]
    username = register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/experiment")
    page.click(".preset-card:has-text('Tycho')")
    page.click("#btn-run")
    page.wait_for_selector("#section-results:not(.hidden)", timeout=15000)
    # text_content: the words themselves, not as CSS sets them (uppercase)
    assert page.text_content("#result-crater-type").strip() == "Complex crater"
    assert "km" in page.inner_text("#res-crater-diam")
    # +15 XP shows up in the navbar badge
    page.wait_for_function("document.querySelector('.user-badge__xp')?.textContent.startsWith('15')")
    assert username in page.inner_text(".user-badge")


def test_expired_session_returns_to_login(page, server):
    import sqlite3
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    # Let the landing page's own /api/auth/me finish first.  Each valid request
    # slides the session expiry forward, so a request still in flight would
    # overwrite the expiry written below and revive the session (seen on CI).
    page.wait_for_load_state("networkidle")
    conn = sqlite3.connect(server["db"])
    conn.execute("UPDATE user_sessions SET expires_at = '2000-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()
    goto(page, f"{base}/experiment")
    wait_url(page, f"{base}/login?next=%2Fexperiment")
    # Signing in again picks up where the session ran out
    register(page, base, open_login=False)
    wait_url(page, f"{base}/experiment")


def test_an_expired_session_on_the_lobby_only_shows_the_way_in(page, server):
    import sqlite3
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    page.wait_for_load_state("networkidle")       # see test_expired_session_returns_to_login
    conn = sqlite3.connect(server["db"])
    conn.execute("UPDATE user_sessions SET expires_at = '2000-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()
    # Still holding the token, the lobby sends you on to the main page, whose
    # first request finds the session gone and sends you back, signed out
    page.goto(f"{base}/lobby", wait_until="commit")
    page.wait_for_selector(".nav-auth__signin")
    page.wait_for_load_state("networkidle")
    assert page.url == f"{base}/lobby"
    assert page.evaluate("localStorage.getItem('lunalab_token')") is None


# ---------------------------------------------------------------------------
# The main page (/) and your progress (/home)
# ---------------------------------------------------------------------------

def test_signing_in_lands_on_the_main_page_and_the_lobby_sends_you_back_to_it(page, server):
    """The main page's buttons open the tools, with no sign-in on the way."""
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")                    # signing in lands here
    page.wait_for_selector(".user-badge")
    assert page.locator(".lobby-intro").count() == 1
    # The name in the corner goes here too
    assert page.get_attribute(".navbar__brand", "href") == "/"
    page.goto(f"{base}/lobby", wait_until="commit")
    wait_url(page, f"{base}/")
    page.wait_for_selector(".user-badge")
    assert errors == []
    page.click("#btn-start")                       # "Pick a spot on the Moon"
    wait_url(page, f"{base}/moon")


def test_your_progress_is_in_the_user_menu(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    page.locator(".user-badge").hover()
    page.click("#nav-user a[href='/home']")
    wait_url(page, f"{base}/home")
    page.wait_for_selector("#home-level:not([hidden])")
    assert page.title() == "LunaLab — My progress"
    assert page.text_content(".page-header__title").strip() == "My progress"
    assert page.get_attribute("#nav-user a[href='/home']", "aria-current") == "page"
    assert "navbar__group-btn--active" in page.get_attribute(".user-badge", "class").split()
    assert page.locator("a[href='/?intro']").count() == 0
    assert errors == []


def test_your_progress_signed_out_asks_you_to_sign_in_then_shows(page, server):
    """Like any page but the main one: sign in, then back to it."""
    base = server["base"]
    goto(page, f"{base}/home")
    wait_url(page, f"{base}/login?next=%2Fhome")
    register(page, base, open_login=False)
    wait_url(page, f"{base}/home")
    page.wait_for_selector("#home-level:not([hidden])")


def test_a_new_player_s_page_shows_level_one_and_where_to_start(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    username = register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/home")
    page.wait_for_selector("#home-empty:not([hidden])")
    assert page.text_content("#home-name") == username
    assert page.text_content("#home-rank") == "Cadet Researcher"
    page.wait_for_selector("#home-level:not([hidden])")
    assert page.text_content("#home-level-now") == "Lv.1"
    assert page.text_content("#home-level-next") == "Lv.2"
    assert page.text_content("#home-level-xp") == "0 / 100 XP"
    assert page.get_attribute("#home-level-bar", "aria-valuenow") == "0"
    assert page.is_hidden("#home-latest") and page.is_hidden("#home-recent")
    assert page.get_attribute("#home-empty a", "href") == "/moon"
    # Every mission, easiest first, none tried yet, and where to begin
    page.wait_for_selector("#home-missions:not([hidden])")
    missions = page.eval_on_selector_all(".home-mission", "els => els.map(e => e.dataset.mission)")
    assert missions == ["apollo_tranquillity", "tycho_crater", "grazing_skimmer", "dinosaur_extinction"]
    assert page.locator(".home-mission--tried").count() == 0
    assert page.locator(".home-mission__meta:has-text('Not tried yet')").count() == 4
    assert page.text_content("#home-missions-next").startswith("Start with the easiest:")
    assert page.get_attribute("#home-missions-next-link", "href") == "/challenge?mission=apollo_tranquillity"
    # No background jobs, so no panel for them
    page.wait_for_load_state("networkidle")
    assert page.is_hidden("#home-jobs")
    assert errors == []


def test_your_own_page_follows_your_missions_and_background_jobs(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    page.wait_for_load_state("networkidle")
    # Grade S on the easiest mission, and a batch job sent off
    page.evaluate("""() => apiPost('/api/challenges/apollo_tranquillity/run',
        {simulation: {impactor_diameter: 5, impact_velocity: 16000, impact_angle: 45}})""")
    page.evaluate("() => apiPost('/api/jobs', {type: 'inference_batch', params: {crater_diameters: [18.8]}})")

    # The first answer about the jobs says it is still running: the page
    # asks again on its own until it is done
    asked = []
    def first_still_running(route):
        asked.append(route.request.url)
        if len(asked) > 1:
            return route.continue_()
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"jobs": [{
            "id": 1, "type": "inference_batch", "status": "running", "progress": 0.4,
            "cancel_requested": False, "params": {}, "created_at": "2026-12-25T00:00:00+00:00"}]}))
    page.route("**/api/jobs", first_still_running)

    goto(page, f"{base}/home")
    page.wait_for_selector("#home-jobs:not([hidden]) .home-job__percent:text-is('40%')")
    assert page.get_attribute(".home-job a", "href") == "/batch"
    assert page.text_content(".home-job a") == "Batch Inference"
    page.wait_for_selector("#home-jobs-list [data-status]:text-is('succeeded')")
    assert page.locator(".home-job__percent").count() == 0
    assert len(asked) >= 2

    # 165 XP (15 for the run, 150 for the S) is Lv.2, which starts at 100:
    # 65 of the 300 it takes to Lv.3, the span the rule shows; the navbar
    # badge keeps the running total
    page.wait_for_function("document.getElementById('home-level-xp').textContent === '65 / 300 XP'")
    assert page.text_content("#home-level-now") == "Lv.2"
    assert page.get_attribute("#home-level-bar", "aria-valuenow") == "65"
    assert page.get_attribute("#home-level-bar", "aria-valuemax") == "300"
    assert page.text_content(".user-badge__xp").startswith("165")

    # The mission is ticked off with its grade; next is the easiest not tried
    page.wait_for_selector(".home-mission--tried[data-mission='apollo_tranquillity']")
    assert page.text_content(".home-mission--tried .home-mission__grade") == "S"
    assert page.locator(".home-mission--tried").count() == 1
    assert page.text_content("#home-missions-next").startswith("Next:")
    page.click("#home-missions-next-link")
    wait_url(page, f"{base}/challenge?mission=tycho_crater")
    page.wait_for_function("document.getElementById('mission-title').textContent === 'Mission 1: Replicate Tycho Crater'")
    assert errors == []


def test_next_mission_once_every_one_is_tried(page, server):
    """All tried: next is the easiest still short of S; all at S, there is no next."""
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/home")
    page.wait_for_selector("#home-missions:not([hidden])")     # the page's own answer is in
    tried = """grades => renderMissions(grades.map((grade, i) => ({challenge_id: 'm' + i,
        title: 'Mission ' + i, difficulty: 'Easy', stars: i + 1, attempts: 2, best_grade: grade,
        last_attempt_at: null})))"""
    page.evaluate(tried, ["S", "B", "A"])
    assert page.text_content("#home-missions-next").startswith("Next:")
    assert page.get_attribute("#home-missions-next-link", "href") == "/challenge?mission=m1"
    page.evaluate(tried, ["S", "S", "S"])
    assert page.text_content("#home-missions-next") == "Every mission is at grade S."
    assert page.locator("#home-missions-next-link").count() == 0


def test_a_challenge_link_opens_that_mission(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/challenge?mission=grazing_skimmer")
    page.wait_for_function("document.getElementById('mission-title').textContent === 'Mission 2: Low-Angle Grazing Impact'")
    assert "active" in page.get_attribute("#ch-card-grazing_skimmer", "class")
    # A name it does not know: the first mission, as without one
    goto(page, f"{base}/challenge?mission=nope")
    page.wait_for_function("document.getElementById('mission-title').textContent === 'Mission 1: Replicate Tycho Crater'")


def test_your_own_page_picks_up_your_latest_experiment(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/experiment")
    page.click(".preset-card:has-text('Tycho')")
    page.click("#btn-run")
    page.wait_for_selector("#section-results:not(.hidden)", timeout=15000)

    goto(page, f"{base}/home")
    page.wait_for_selector("#home-latest:not([hidden])")
    first = re.fullmatch(r"/experiment\?id=(\d+)", page.get_attribute("#home-latest-link", "href")).group(1)
    assert page.text_content("#home-latest-link") == f"#{first}"
    assert page.get_attribute("#home-latest-open", "href") == f"/experiment?id={first}"
    assert page.text_content("#home-latest-type").strip() == "Complex crater"
    assert "km" in page.inner_text("#home-latest-diameter")
    # One run: nothing to compare it with, nothing under it
    assert page.is_hidden("#home-latest-compare") and page.is_hidden("#home-recent")
    assert page.is_hidden("#home-empty")
    # +15 XP of the 100 that Lv.2 needs
    page.wait_for_selector("#home-level:not([hidden])")
    assert page.text_content("#home-level-xp") == "15 / 100 XP"
    page.wait_for_function("document.getElementById('home-level-fill').style.getPropertyValue('--progress') === '0.15'")

    # A second run: it is the latest now, compared with the first, which moves down
    second = page.evaluate("""async () => (await apiPost('/api/simulations',
        {impactor_diameter: 50, impact_velocity: 15000, impact_angle: 45})).experiment_id""")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#home-recent:not([hidden])")
    assert page.get_attribute("#home-latest-link", "href") == f"/experiment?id={second}"
    assert page.get_attribute("#home-latest-compare", "href") == f"/compare?ids={first},{second}"
    assert page.locator("#home-recent-body tr").count() == 1
    assert page.get_attribute("#home-recent-body a", "href") == f"/experiment?id={first}"
    assert errors == []


def test_challenge_run_updates_records_table(page, server):
    base = server["base"]
    username = register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/challenge")
    page.wait_for_selector("#challenge-form")
    page.click("#btn-run-challenge")
    page.wait_for_selector("#section-evaluation:not(.hidden)", timeout=15000)
    assert page.inner_text("#eval-grade-badge") in {"S", "A", "B", "C"}
    page.wait_for_selector(f"#records-body td:has-text('{username}')")


def test_navigating_away_mid_auth_check_keeps_session(page, server):
    """Regression: leaving a page while /api/auth/me was in flight logged the user out."""
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    for path in ["/experiment", "/history", "/challenge", "/experiment"]:
        goto(page, f"{base}{path}")          # navigate immediately, mid auth check
    wait_url(page, f"{base}/experiment")
    page.wait_for_timeout(500)
    assert page.evaluate("localStorage.getItem('lunalab_token')")
    assert "/login" not in page.url


@pytest.mark.parametrize("next_param", [
    "//evil.example", "%2F%2Fevil.example", "/%5Cevil.example", "/%09/evil.example",
    "https://evil.example", "javascript:alert(1)", "/login",
])
def test_login_next_param_cannot_redirect_off_site(page, server, next_param):
    """Test plan B-12: an open redirect via ?next= must land on the main page (/) instead."""
    base = server["base"]
    goto(page, f"{base}/login?next={next_param}")
    register(page, base, open_login=False)
    wait_url(page, f"{base}/")


def test_username_markup_is_shown_as_text(page, server):
    """Test plan B-13: a username containing HTML is displayed, not executed."""
    base = server["base"]
    evil = f"<img src=x onerror=window.pwned=1>{uuid.uuid4().hex[:4]}"
    goto(page, f"{base}/login")
    page.click("#tab-btn-register")
    page.fill("#auth-username", evil[:30])
    page.fill("#auth-password", "pass1234")
    page.click("#auth-submit-btn")
    wait_url(page, f"{base}/")
    goto(page, f"{base}/experiment")
    page.wait_for_selector(".user-badge__name")
    assert page.inner_text(".user-badge__name") == evil[:30]
    assert page.evaluate("window.pwned") is None


# ---------------------------------------------------------------------------
# Science pages: case study, inference, surface age
# ---------------------------------------------------------------------------

def _collect_errors(page):
    """Uncaught exceptions and console errors, except the CDN requests the page fixture aborts."""
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and "net::ERR_FAILED" not in m.text and errors.append(m.text))
    return errors


def test_case_study_shows_geometry_and_findings(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/case-study")
    page.wait_for_selector("#cs-content:not(.hidden)")
    # The ephemeris confirms the flash was visible: two passing checks
    assert page.locator("#geometry-checks .check--pass").count() == 2
    assert "Inverting the model" in page.inner_text("#findings")
    page.select_option("#material-select", "rock")
    assert "competent rock" in page.inner_text("#chain")
    assert errors == []


def test_inference_presets_fill_the_form_and_run(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/inference")
    page.wait_for_selector("#inf-content:not(.hidden)")
    # The default preset is the crater alone: no luminous-efficiency card
    assert "Luminous efficiency" not in page.inner_text("#headline")
    page.click(".preset[data-id='2013-flash']")
    page.wait_for_function("document.querySelector('#headline').textContent.includes('Luminous efficiency')")
    assert page.input_value("#in-light") == "7100000"
    page.click(".preset[data-id='copernicus']")
    page.wait_for_function("document.querySelector('#headline-note').textContent.includes('competent-rock')")
    assert errors == []


def test_inference_custom_crater(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/inference")
    page.wait_for_selector("#inf-content:not(.hidden)")
    page.fill("#in-diameter", "500")
    page.fill("#in-light", "")
    page.fill("#in-velocity", "")
    page.click("#btn-infer")
    page.wait_for_function("document.querySelector('#headline-note').textContent.startsWith('500 m')")
    assert page.locator(".preset--active").count() == 0


def test_surface_age_simulation_and_time_slider(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/surface-age")
    page.wait_for_selector("#fit-rows tr")
    today = page.inner_text("#clock")
    assert today.startswith("today") and int(re.search(r"([\d,]+) craters", today).group(1).replace(",", "")) > 1000
    # Back to the moment the surface formed: no craters yet
    page.fill("#time-slider", "0")
    page.dispatch_event("#time-slider", "input")
    assert re.search(r"· 0 craters", page.inner_text("#clock"))
    # A younger surface, re-simulated
    page.fill("#age-slider", "2")
    page.dispatch_event("#age-slider", "change")
    page.wait_for_function("document.querySelector('#fit-rows').textContent.includes('True age: 2.0')")
    assert errors == []


def test_surface_age_count_area_toggle_and_site_map(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/surface-age")
    page.wait_for_function("document.querySelector('#sites-finding').textContent.length > 0")
    assert page.inner_text("#sites-finding").startswith("Every crater within 150 km")
    page.click(".toggle__btn[data-area='unit']")
    page.wait_for_function("document.querySelector('#sites-finding').textContent.startsWith('On the mapped unit')")
    page.select_option("#site-select", "apollo17")
    page.wait_for_timeout(500)
    assert errors == []


def test_every_page_links_to_the_science_pages(page, server):
    base = server["base"]
    science = {"/case-study", "/inference", "/surface-age", "/equilibrium"}
    hrefs = "els => els.map(e => e.getAttribute('href'))"
    goto(page, f"{base}/lobby")                    # signed out: signed in, it sends you on to /
    assert science <= set(page.eval_on_selector_all(".navbar__links a", hrefs)), "/lobby"
    register(page, base)
    wait_url(page, f"{base}/")
    for path in ["/", "/home", "/experiment", "/challenge", "/history", "/case-study",
                 "/inference", "/surface-age", "/equilibrium"]:
        goto(page, f"{base}{path}")
        assert science <= set(page.eval_on_selector_all(".navbar__links a", hrefs)), path


def test_inference_shows_the_last_preset_clicked(page, server):
    """Regression: a slow earlier response (the flash preset) overwrote a later one."""
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/inference")
    page.wait_for_selector("#inf-content:not(.hidden)")
    # Count the two answers: networkidle cannot, since the page reached it
    # at load and wait_for_load_state returns at once (a slow CI read the
    # note before either answer came)
    answered = []
    page.on("requestfinished", lambda r: answered.append(r.url) if "/api/inference" in r.url else None)
    page.click(".preset[data-id='2013-flash']")      # ~1M samples: the slow one
    page.click(".preset[data-id='linne']")           # 300k samples: answers first
    for _ in range(600):
        if len(answered) >= 2:
            break
        page.wait_for_timeout(100)
    assert len(answered) >= 2, "the two inferences never both answered"
    page.wait_for_timeout(300)
    note = page.inner_text("#headline-note")
    assert note.startswith("2,200 m") and "flash" not in note


def test_batch_job_runs_in_the_background_and_shows_its_result(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/batch")
    page.wait_for_selector("#jobs-empty:not(.hidden)")

    page.fill("#in-diameters", "18.8\n43, 2000")
    assert page.inner_text("#diameter-hint").startswith("3 craters")
    page.click("#btn-submit")

    # The worker thread picks the job up; the page polls until it is done
    page.wait_for_selector("#jobs-body tr [data-status]:text-is('succeeded')")
    page.wait_for_selector("#result-content:not(.hidden)")
    assert page.locator("#result-body tr").count() == 3
    assert page.inner_text("#result-body tr:nth-child(3) td:nth-child(2)") == "Rock"
    assert page.locator("#jobs-body button[data-action='cancel']").count() == 0

    # The job belongs to the account, not the page: it is still there after a reload
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#result-content:not(.hidden)")
    assert page.locator("#jobs-body tr").count() == 1


def test_outdated_batch_result_is_flagged_and_can_be_run_again(page, server):
    import sqlite3
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/batch")
    page.wait_for_selector("#jobs-empty:not(.hidden)")
    page.fill("#in-diameters", "18.8")
    page.fill("#in-seed", "3")
    page.click("#btn-submit")
    page.wait_for_selector("#result-content:not(.hidden)")
    assert "seed 3" in page.inner_text("#result-provenance")
    assert page.locator("[data-outdated]").count() == 0
    first_row = page.inner_text("#result-body tr")

    # As if the model had been changed since the job ran
    conn = sqlite3.connect(server["db"])
    conn.execute("UPDATE jobs SET provenance_json = ?", ('{"fingerprint": "older", "numpy": "1.0"}',))
    conn.commit()
    conn.close()
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("[data-outdated]")
    page.wait_for_selector("#result-outdated:not(.hidden)")

    page.click("#jobs-body button[data-action='rerun']")
    page.wait_for_function("document.querySelectorAll('#jobs-body tr').length === 2")
    page.wait_for_selector("#result-content:not(.hidden) >> #result-provenance:has-text('seed 3')")
    page.wait_for_selector("#jobs-body tr:first-child [data-status]:text-is('succeeded')")
    # The new job is current; the old one is still listed, still flagged
    assert page.locator("#jobs-body tr:first-child [data-outdated]").count() == 0
    assert page.locator("#jobs-body tr:nth-child(2) [data-outdated]").count() == 1
    page.wait_for_selector("#result-outdated", state="hidden")
    assert page.inner_text("#result-body tr") == first_row   # same seed, same numbers


def test_batch_rejects_a_bad_list_before_submitting(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/batch")
    page.wait_for_selector("#jobs-empty:not(.hidden)")

    page.fill("#in-diameters", "18.8\nbig")
    assert "not a positive number" in page.inner_text("#diameter-hint")
    page.click("#btn-submit")
    page.wait_for_selector(".toast")
    assert page.locator("#jobs-body tr").count() == 0


def test_batch_loads_craters_around_a_landing_site(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/batch")
    page.wait_for_selector("#in-site option", state="attached")   # options are never "visible"

    page.select_option("#in-site", "change5")
    page.select_option("#in-radius", "25")
    page.click("#btn-load-site")
    page.wait_for_function("document.getElementById('in-diameters').value.length > 0")
    # Catalogue diameters are in km; the job takes metres
    first = float(page.input_value("#in-diameters").split()[0])
    assert first >= 1000
    assert "crater" in page.inner_text("#diameter-hint")


def test_equilibrium_job_runs_and_draws_its_result(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/equilibrium")
    page.wait_for_selector("#jobs-empty:not(.hidden)")

    # A small square and one run: a few seconds of work
    page.select_option("#in-size", "500")
    page.fill("#in-runs", "1")
    page.click("#btn-submit")
    page.wait_for_selector("#jobs-body tr [data-status]:text-is('succeeded')", timeout=120_000)
    page.wait_for_selector("#result-content:not(.hidden)")
    assert page.inner_text("#jobs-body tr td:nth-child(3)") == "5"
    assert page.inner_text("#sum-saturation") == "2.2%"
    assert page.inner_text("#sum-ratio") != "–"
    # One run has no scatter to give the slope an error
    beta = page.inner_text("#sum-beta")
    assert beta != "–" and "±" not in beta
    # With more runs the error follows the slope
    page.evaluate("""() => renderSummary({...currentResult,
        slope: {...currentResult.slope, beta: 1.9, beta_error: 0.081}})""")
    assert page.inner_text("#sum-beta") == "1.9 ± 0.08"
    page.evaluate("() => renderSummary(currentResult)")

    # The radius axis writes each tick in full, not "5 … 10 2 3 4 5" for 5 … 10, 20, 30, 40, 50
    # (the stub Plotly draws nothing, so check the ticks the page hands it)
    assert page.evaluate("() => logTicks([5, 12, 50])") == {
        "tickmode": "array", "tickvals": [5, 10, 20, 30, 50], "ticktext": ["5", "10", "20", "30", "50"]}
    # A range too short for three of 1, 2, 3, 5 gets every digit
    assert page.evaluate("() => logTicks([5, 12.5]).tickvals") == [5, 6, 7, 8, 9, 10]
    ticks = page.evaluate("() => logTicks(currentResult.radii).tickvals")
    assert len(ticks) >= 2 and ticks == sorted(ticks), ticks

    # The slider steps back through the exposure
    assert page.inner_text("#time-value") == "X = 1.00"
    page.eval_on_selector("#in-time", "el => { el.value = 0; el.dispatchEvent(new Event('input')); }")
    assert page.inner_text("#time-value") == "X = 0.05"

    # The result, too, is in Traditional Chinese (dates are written in the page's language
    # when drawn, so reload after switching)
    choose_language(page, "zh-TW")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#result-content:not(.hidden)")
    page.wait_for_load_state("networkidle")
    missing = page.evaluate(f"() => [...LunaI18n.missing].filter(t => !({DATA_ONLY_JS})(t))")
    assert not missing, missing


def test_the_main_page_writes_its_headline_and_sketches_its_drawings(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")                    # signing in lands on the main page
    # The headline is written out, then handed back to the stylesheet
    page.wait_for_function(
        "() => !document.documentElement.classList.contains('lobby-writing')"
        " && getComputedStyle(document.querySelector('.lobby-intro__title')).maskImage === 'none'",
        timeout=8000,
    )
    page.wait_for_function("() => getComputedStyle(document.querySelector('.lobby-intro__actions')).opacity === '1'")
    # A drawing turns into inline SVG and sketches itself once it is in view
    drawing = page.locator(".chapter__drawing svg").first
    drawing.wait_for(state="attached")
    assert drawing.get_attribute("aria-hidden") == "true"
    # Straight there: the site scrolls smoothly, and a smooth scroll cut
    # short can leave the drawing below the fold
    page.evaluate("document.querySelector('.chapter__drawing svg').scrollIntoView({block: 'center', behavior: 'instant'})")
    state = ("() => { const svg = document.querySelector('.chapter__drawing svg'); const r = svg.getBoundingClientRect();"
             " return {waiting: svg.querySelectorAll('path[style], rect[style], circle[style], ellipse[style], line[style]').length,"
             " top: Math.round(r.top), bottom: Math.round(r.bottom), viewport: innerHeight,"
             " running: svg.getAnimations({subtree: true}).length}; }")
    try:
        page.wait_for_function(f"() => ({state})().waiting === 0", timeout=15000)
    except Exception:
        pytest.fail(f"the drawing was not sketched: {page.evaluate(state)}")
    assert errors == []


def test_main_page_login_and_titles_hold_still_for_reduced_motion(browser, server):
    base = server["base"]
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    page = ctx.new_page()
    try:
        goto(page, f"{base}/login")
        # The photograph holds still, with its notes already drawn
        assert page.evaluate("getComputedStyle(document.querySelector('.login-photo__frame')).animationName") == "none"
        assert page.evaluate("getComputedStyle(document.querySelector('.login-notes .loop')).strokeDashoffset") == "0px"
        register(page, base, open_login=False)
        wait_url(page, f"{base}/")                 # the main page, where signing in lands
        page.wait_for_load_state("load")
        assert page.evaluate("document.documentElement.classList.contains('lobby-writing')") is False
        # The drawings stay plain images
        assert page.locator(".chapter__drawing img").count() > 0
        assert page.locator(".chapter__drawing svg").count() == 0
        # Page titles stay whole
        goto(page, f"{base}/inference")
        page.wait_for_load_state("load")
        assert page.locator(".page-header__title .title-drop__char").count() == 0
        assert page.evaluate("getComputedStyle(document.querySelector('.page-header__title')).visibility") == "visible"
    finally:
        ctx.close()


def test_page_titles_drop_in_letter_by_letter_and_come_back_whole(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/equilibrium")
    title = page.locator(".page-header__title")
    # In pieces while it falls, and the translator is told to leave it alone
    page.wait_for_selector(".page-header__title .title-drop__char", state="attached", timeout=5000)
    assert title.get_attribute("translate") == "no"
    assert title.get_attribute("aria-label") == "Crater Equilibrium"
    # Then the plain text again, still translatable
    page.wait_for_function(
        "!document.querySelector('.page-header__title .title-drop__char')", timeout=5000)
    assert title.inner_text().strip().lower() == "crater equilibrium"
    assert title.get_attribute("translate") is None
    assert page.evaluate("document.documentElement.classList.contains('title-drop-pending')") is False

    # A page script rewriting the title mid-drop wins
    goto(page, f"{base}/history")
    page.wait_for_selector(".page-header__title .title-drop__char", state="attached", timeout=5000)
    page.evaluate("document.querySelector('.page-header__title').textContent = 'Rewritten'")
    page.wait_for_timeout(1500)
    assert title.inner_text().strip().lower() == "rewritten"
    assert title.get_attribute("translate") is None
    assert errors == []


@pytest.mark.parametrize("width,height", [(1440, 900), (1920, 1000), (1100, 800), (390, 844)])
def test_login_photo_covers_its_box_and_keeps_the_crater_in_view(browser, server, width, height):
    """The frame is cropped like a cover image but held on the crater: at any
    window shape it leaves no edge showing, and the crater and its name stay
    inside the photo's box (reduced motion, so nothing is mid-animation)."""
    ctx = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    page = ctx.new_page()
    try:
        goto(page, f"{server['base']}/login")
        page.wait_for_function("document.querySelector('.login-photo img').complete")
        r = page.evaluate("""() => {
            const rect = el => el.getBoundingClientRect().toJSON();
            const name = [...document.querySelectorAll('.login-notes .name')]
                .find(el => el.getClientRects().length);
            return { box: rect(document.querySelector('.login-photo')),
                     frame: rect(document.querySelector('.login-photo__frame')),
                     name: rect(name) };
        }""")
        box, frame, name = r["box"], r["frame"], r["name"]
        # No edge of the photo inside its box
        assert frame["left"] <= box["left"] + 0.5 and frame["right"] >= box["right"] - 0.5
        assert frame["top"] <= box["top"] + 0.5 and frame["bottom"] >= box["bottom"] - 0.5
        # The crater's centre (66% across, half way down the frame) is in the box
        cx = frame["left"] + 0.66 * frame["width"]
        cy = frame["top"] + 0.5 * frame["height"]
        assert box["left"] < cx < box["right"] and box["top"] < cy < box["bottom"]
        # Its name is not cut off
        assert name["left"] >= box["left"] and name["right"] <= box["right"]
        assert name["top"] >= box["top"]
    finally:
        ctx.close()


def test_navbar_groups_open_on_hover_and_from_the_keyboard(page, server):
    base = server["base"]
    errors = _collect_errors(page)
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/batch")
    impact = page.locator("[aria-controls='nav-impact']")
    reverse = page.locator("[aria-controls='nav-reverse']")
    impact.wait_for()
    # The group holding the current page is marked
    assert "navbar__group-btn--active" in reverse.get_attribute("class")
    assert not page.locator("#nav-impact").is_visible()

    # Hover opens; moving to the other group swaps; leaving closes
    impact.hover()
    page.wait_for_selector("#nav-impact a[href='/moon']", state="visible")
    reverse.hover()
    page.wait_for_selector("[aria-controls='nav-impact'][aria-expanded='false']")
    page.locator("#nav-reverse a[href='/inference']").hover()        # across to the menu: stays open
    assert reverse.get_attribute("aria-expanded") == "true"
    page.mouse.move(640, 700)
    page.wait_for_selector("#nav-reverse", state="hidden")

    # The user badge opens History and Logout
    page.locator(".user-badge").hover()
    page.click("#nav-user a[href='/history']")
    wait_url(page, f"{base}/history")
    page.wait_for_selector(".user-badge.navbar__group-btn--active")

    # Keyboard: Tab onto a group opens it, Enter steps in, Escape closes
    page.mouse.move(640, 700)
    page.focus(".navbar__brand")
    page.keyboard.press("Tab")
    page.wait_for_selector("[aria-controls='nav-impact'][aria-expanded='true']")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.getAttribute('href')") == "/moon"
    page.keyboard.press("Escape")
    page.wait_for_selector("[aria-controls='nav-impact'][aria-expanded='false']")
    assert page.evaluate("document.activeElement.getAttribute('aria-controls')") == "nav-impact"
    assert errors == []


def test_phone_menu_opens_navigates_and_fits_the_screen(browser, server):
    base = server["base"]
    ctx = browser.new_context(viewport={"width": 390, "height": 780})
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    page = ctx.new_page()
    try:
        register(page, base)
        wait_url(page, f"{base}/")
        toggle = page.locator(".navbar__toggle")
        toggle.wait_for()
        assert toggle.text_content().strip() == "Menu"           # the main page is none of the pages
        goto(page, f"{base}/moon")
        toggle.wait_for()
        assert toggle.text_content().strip() == "3D Moon"        # names the current page
        assert not page.locator(".navbar__links").is_visible()   # collapsed until asked for

        toggle.click()
        page.wait_for_selector(".navbar__toggle[aria-expanded='true']")
        page.keyboard.press("Escape")
        page.wait_for_selector(".navbar__toggle[aria-expanded='false']")

        # The panel lists both groups' pages under small headings
        toggle.click()
        page.click(".navbar__links .navbar__link:has-text('Batch')")
        wait_url(page, f"{base}/batch")
        page.locator(".navbar__toggle").wait_for()
        assert page.locator(".navbar__toggle").text_content().strip() == "Batch"

        # History is in the user menu, which opens on a tap
        page.click(".user-badge")
        page.click("#nav-user a[href='/history']")
        wait_url(page, f"{base}/history")
        page.wait_for_function("document.querySelector('.navbar__toggle').textContent.trim() === 'History'")
        # So is your progress
        page.click(".user-badge")
        page.click("#nav-user a[href='/home']")
        wait_url(page, f"{base}/home")
        page.wait_for_function("document.querySelector('.navbar__toggle').textContent.trim() === 'My progress'")

        # No page scrolls sideways on a phone
        for path in ("/home", "/", "/experiment", "/challenge", "/batch", "/history", "/surface-age"):
            goto(page, f"{base}{path}")
            # Measure the settled page: tables and charts arrive after the HTML
            page.wait_for_load_state("networkidle")
            widths = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
            assert widths[0] <= widths[1] + 1, f"{path} is {widths[0]}px wide on a {widths[1]}px screen"
    finally:
        ctx.close()


# Untranslated text that is only numbers and units is data, and so is text
# that already has Chinese in it
DATA_ONLY_JS = """text => {
    const words = text.replace(/<\\/?\\d+\\/?>/g, '')
        .replace(/\\b(km\\/s|kg\\/m³|km|kg|cm|m|XP|Lv|[kMGTPE]?J|Ga|Gyr|log₁₀)\\b/g, '');
    return !/[A-Za-z]{2}/.test(words) || /[\\u4e00-\\u9fff]/.test(text);
}"""


def choose_language(page, code):
    page.select_option(".lang-select__menu", code)
    page.wait_for_function("code => document.documentElement.lang === code", arg=code)


def test_phone_menu_button_says_menu_in_the_chosen_language(browser, server):
    """The lobby is none of the menu's pages, so the button says Menu: in Chinese too."""
    base = server["base"]
    ctx = browser.new_context(viewport={"width": 390, "height": 780})
    ctx.route(EXTERNAL_CDN, _offline_cdn)
    page = ctx.new_page()
    label = "document.querySelector('.navbar__toggle').textContent.trim() === {!r}".format
    try:
        goto(page, f"{base}/lobby")                 # signed out: the lobby is open
        page.locator(".navbar__toggle").wait_for()
        page.wait_for_function(label("Menu"))
        choose_language(page, "zh-TW")
        page.wait_for_function(label("選單"))
        goto(page, f"{base}/lobby")                 # chosen before the page loads
        page.wait_for_function(label("選單"))
        choose_language(page, "en")
        page.wait_for_function(label("Menu"))
    finally:
        ctx.close()


def test_language_button_translates_the_page_and_the_choice_persists(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/batch")
    page.wait_for_selector("#jobs-empty:not(.hidden)")
    assert page.text_content(".page-header__title").strip() == "Batch Inference"
    # Only the two languages the site is written for
    assert page.eval_on_selector_all(".lang-select__menu option", "os => os.map(o => o.value)") == ["en", "zh-TW"]

    choose_language(page, "zh-TW")
    assert page.text_content(".page-header__title").strip() == "批次反演"
    assert page.text_content(".navbar__link--active").strip() == "批次"
    assert page.title() == "LunaLab — 批次反演"
    assert page.get_attribute("label[for='in-seed']", "title") == "相同的種子會得到完全相同的結果"
    # The card title keeps its icon element; only the words change
    assert page.inner_text("#jobs-empty .empty-state__title") == "尚無任務"

    # Text a script writes later is translated as it appears, values and all
    page.fill("#in-diameters", "18.8\n43\n2000")
    page.wait_for_function("document.getElementById('diameter-hint').textContent === '3 個撞擊坑（上限 500）'")

    # The choice follows the user to the next page
    goto(page, f"{base}/history")
    page.wait_for_function("document.querySelector('.page-header__title').textContent === '實驗歷史'")
    assert page.input_value(".lang-select__menu") == "zh-TW"

    # Switching back restores the English source
    choose_language(page, "en")
    assert page.text_content(".page-header__title").strip() == "Experiment History"
    assert page.title() == "LunaLab — Experiment History"


def test_translation_moves_inline_elements_without_replacing_them(page, server):
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    goto(page, f"{base}/inference")
    paragraph = "p.explain:has(strong)"
    page.wait_for_selector(paragraph)
    # Tag the <strong> so we can tell the same element from a copy
    page.evaluate("document.querySelector('p.explain strong').dataset.probe = 'original'")
    choose_language(page, "zh-TW")
    assert page.inner_text(f"{paragraph} strong[data-probe='original']") == "能量"
    assert "撞擊坑大致決定的是" in page.inner_text(paragraph)
    choose_language(page, "en")
    assert page.inner_text(f"{paragraph} strong[data-probe='original']") == "energy"


def test_charts_are_translated_and_redrawn_on_a_language_switch(page, server):
    """Plotly draws its own text: titles, axes and legends go through the dictionary too."""
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    calls = []
    page.expose_function("recordPlot", lambda labels: calls.append(labels))
    # The stub Plotly records the axis titles and trace names each draw receives
    record = "(el, data, layout) => { recordPlot([layout.xaxis && layout.xaxis.title, ...data.map(d => d.name)]); return Promise.resolve(); }"
    page.route("https://cdn.plot.ly/**", lambda route: route.fulfill(
        status=200, content_type="application/javascript",
        body=f"window.Plotly = {{ newPlot: {record}, react: {record} }};"))
    choose_language(page, "zh-TW")
    goto(page, f"{base}/case-study")
    page.wait_for_function("document.getElementById('findings').textContent.includes('星曆')")
    page.wait_for_timeout(500)
    assert any("預測撞擊坑直徑（m）" in c for c in calls), calls
    assert any(any(isinstance(x, str) and x.startswith("多孔月壤（90%") for x in c) for c in calls), calls


def test_no_interface_text_is_left_untranslated(page, server):
    """
    Every page in Traditional Chinese, results included, then in English
    with no Chinese left on it.  Text that is only numbers and units is
    data and stays as it is; so do dates, which the browser writes in the
    page's language.
    """
    base = server["base"]
    register(page, base)
    wait_url(page, f"{base}/")
    # Pages and the action that fills each with results.  The lobby and the
    # sign-in page come last, read signed out as their visitors see them:
    # signed in, each sends you on to the main page
    actions = {
        "/": None, "/experiment": "#btn-run", "/challenge": "#btn-run-challenge", "/home": None,
        "/case-study": None, "/inference": "#btn-infer", "/batch": None, "/equilibrium": None,
        "/surface-age": None, "/history": None, "/compare?ids=1,2": None, "/moon": None,
        "/lobby": ".hall-guess[data-km='5']", "/login": None,
    }
    signed_out = {"/lobby", "/login"}
    session = page.evaluate("() => [localStorage.getItem('lunalab_token'), localStorage.getItem('lunalab_user')]")
    for language in ("zh-TW", "en"):
        page.evaluate("([token, user]) => { localStorage.setItem('lunalab_token', token);"
                      " localStorage.setItem('lunalab_user', user); }", session)
        goto(page, f"{base}/")
        choose_language(page, language)
        problems = {}
        for path, action in actions.items():
            if path in signed_out:
                page.evaluate("() => { localStorage.removeItem('lunalab_token'); localStorage.removeItem('lunalab_user'); }")
            goto(page, f"{base}{path}")
            page.wait_for_load_state("networkidle")
            if action:
                page.click(action)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(1000)
            if language == "zh-TW":
                found = page.evaluate(f"() => [...LunaI18n.missing].filter(t => !({DATA_ONLY_JS})(t))")
            else:
                # Only text that is drawn: the sign-in photo's notes are SVG,
                # which the dictionary does not reach, so each language has
                # its own notes and the other language's are not displayed
                found = page.evaluate("""() => {
                    const out = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                    while (walker.nextNode()) {
                        const node = walker.currentNode, el = node.parentElement;
                        if (/[\\u4e00-\\u9fff]/.test(node.nodeValue) && !el.closest('.lang-select')
                                && el.getClientRects().length) {
                            out.push(node.nodeValue.trim());
                        }
                    }
                    return out;
                }""")
            if found:
                problems[path] = found
        assert not problems, (language, problems)
