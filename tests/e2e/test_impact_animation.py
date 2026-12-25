"""
The impact animation on the experiment page.

It needs three.js and WebGL, so it runs with the 3D Moon tests' browser
(three.js from its CDN; in CI an unreachable CDN fails instead of skipping).
"""

from tests.e2e.test_moon_rendering import skip_unless_ci, webgl_browser  # noqa: F401
from tests.e2e.test_user_flows import goto, playwright_sync, register, server, wait_url  # noqa: F401


def run(page, diameter):
    page.fill("#impactor_diameter", str(diameter))
    page.fill("#impact_velocity", "20000")
    page.fill("#impact_angle", "45")
    page.click("#btn-run")
    try:
        page.wait_for_selector("#section-animation:not(.hidden)")
    except playwright_sync.TimeoutError:
        skip_unless_ci("the impact animation never appeared (error in impact-animation.js, CDN unreachable or no WebGL)")
    return page.text_content("#anim-summary")


def test_new_run_hides_the_previous_impact(webgl_browser, server):
    base = server["base"]
    ctx = webgl_browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(60_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    register(page, base)
    wait_url(page, f"{base}/home")
    goto(page, f"{base}/experiment")

    first = run(page, 100)
    page.click("#btn-new-run")
    assert page.locator("#section-animation").is_hidden()
    assert page.text_content("#anim-play").strip().endswith("Play")     # paused, not playing hidden

    second = run(page, 5000)
    assert page.locator("#section-animation").is_visible()
    assert second != first
    ctx.close()
    assert errors == []
