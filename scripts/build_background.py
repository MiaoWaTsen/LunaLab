"""
Build the site's background, frontend/background.svg: a lunar horizon at night.

    python scripts/build_background.py

A black sky with stars, the Earth as a thin crescent, and three ridges of
lunar horizon, paler with distance, with crater rims in the foreground.  It
stands where the photograph stands in HTML5 UP's "Massively" layout, behind
the white panel.  Random choices come from a fixed seed, so the file is the
same on every run and a change to it is a change to this script.

It also writes frontend/background-live.svg, the same night for the login
page with the sky alive: stars twinkle, brighter ones with a halo among
them, glints flare and vanish, a meteor crosses every second or two, and
the Earth's clouds drift.  The animation lives inside the SVG and stops
for anyone who asks their system for reduced motion.
"""

import math
import os
import random

WIDTH, HEIGHT = 1600, 1000
SEED = 7
OUT = os.path.join(os.path.dirname(__file__), "..", "frontend", "background.svg")
OUT_LIVE = os.path.join(os.path.dirname(__file__), "..", "frontend", "background-live.svg")

CLOUDS = ('<path d="M1175 168c23-13 36 5 56-4s23 7 13 16-40 4-52 13-31-11-17-25Z"/>'
          '<path d="M1211 233c16-7 32 2 43 11s-7 18-23 14-31-18-20-25Z"/>')

# The clouds twice, one disc-width apart, so the drift loops without a jump
CLOUDS_LIVE = f'<g class="clouds">{CLOUDS}<g transform="translate(-140 0)">{CLOUDS}</g></g>'

# Uneven keyframes at linear timing: a twinkle flickers, it does not ease,
# and meteors and clouds move at constant speed
LIVE_STYLE = """<style>
.tw, .glint, .meteor { transform-box: fill-box; transform-origin: center; }
.tw { animation: twinkle linear infinite; }
@keyframes twinkle { 0%, 100% { opacity: 1; transform: scale(1); } 18% { opacity: .08; transform: scale(.55); } 30% { opacity: 1; transform: scale(1.3); } 52% { opacity: .3; transform: scale(.8); } 74% { opacity: .95; transform: scale(1.1); } }
.glint { animation: glint linear infinite; opacity: 0; }
@keyframes glint { 0% { opacity: 0; transform: scale(0) rotate(0deg); } 6% { opacity: 1; transform: scale(1) rotate(25deg); } 14% { opacity: 0; transform: scale(.1) rotate(60deg); } 100% { opacity: 0; transform: scale(0) rotate(60deg); } }
.meteor { opacity: 0; animation-timing-function: linear; animation-iteration-count: infinite; }
.clouds { animation: drift 90s linear infinite; }
@keyframes drift { to { transform: translateX(140px); } }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; } .meteor, .glint { display: none; } }
"""

# In user space: a horizontal line's bounding box has no height, and a
# gradient over the bounding box would then not be painted at all
TRAIL_LENGTH = 200
LIVE_DEFS = (
    f'<linearGradient id="trail" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="{TRAIL_LENGTH}" y2="0">'
    '<stop offset="0" stop-color="#ffffff" stop-opacity="0"/>'
    '<stop offset=".75" stop-color="#ffe3c4" stop-opacity=".5"/>'
    '<stop offset="1" stop-color="#ffffff" stop-opacity="1"/></linearGradient>'
    '<filter id="glow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="2.5"/></filter>'
)

# Six meteors on cycles that share no rhythm: one crosses every second or
# two, each in about two thirds of a second, never in the same place twice
# running.  (start x, start y, angle, cycle s, delay s)
METEOR_PATHS = [
    (140, 60, 18, 5.3, 0.6),
    (760, 30, 27, 7.1, 2.1),
    (420, 120, 14, 8.9, 3.4),
    (1020, 70, 31, 6.2, 4.6),
    (260, 220, 22, 10.7, 5.8),
    (620, 160, 35, 12.3, 7.9),
]
GLINTS = 7
BRIGHT_STARS = 36


def live_sky(rng: random.Random) -> tuple[str, str, str]:
    """Extra style, the sky's added stars and glints, and the meteors."""
    keyframes, meteors = [], []
    for n, (x, y, angle, cycle, delay) in enumerate(METEOR_PATHS):
        streak = 0.55 + rng.random() * 0.25            # seconds in view
        end = streak / cycle * 100
        # ...and burn out in the sky, before the hills (they are drawn over them)
        travel = min(520 + rng.random() * 280, (470 - y) / math.sin(math.radians(angle)) - TRAIL_LENGTH)
        keyframes.append(
            f"@keyframes meteor{n} {{ 0% {{ transform: translateX(0); opacity: 0; }} "
            f"{end * 0.12:.2f}% {{ opacity: 1; }} {end * 0.7:.2f}% {{ opacity: 1; }} "
            f"{end:.2f}% {{ transform: translateX({travel:.0f}px); opacity: 0; }} "
            f"100% {{ transform: translateX({travel:.0f}px); opacity: 0; }} }}"
        )
        meteors.append(
            f'<g transform="translate({x} {y}) rotate({angle})">'
            f'<g class="meteor" style="animation-name:meteor{n};animation-duration:{cycle}s;animation-delay:{delay}s">'
            f'<line x1="0" y1="0" x2="{TRAIL_LENGTH}" y2="0" stroke="url(#trail)" stroke-width="2.2" stroke-linecap="round"/>'
            f'<circle cx="{TRAIL_LENGTH}" cy="0" r="6" fill="#ffd9b0" opacity=".55" filter="url(#glow)"/>'
            f'<circle cx="{TRAIL_LENGTH}" cy="0" r="2" fill="#ffffff"/></g></g>'
        )
    bright = "".join(
        f'<g class="tw" style="animation-duration:{2 + rng.random() * 3.5:.1f}s;animation-delay:-{rng.random() * 5:.1f}s">'
        f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{r * 3.2:.1f}" fill="#cfe6ff" opacity=".18"/>'
        f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{r:.1f}" fill="#ffffff"/></g>'
        for cx, cy, r in ((rng.random() * WIDTH, rng.random() * HEIGHT * 0.5, 1.1 + rng.random() * 1.2)
                          for _ in range(BRIGHT_STARS))
    )
    # Four-pointed glints that flare for a moment and are gone.  The group
    # places each one; the animation's transform would replace a transform
    # attribute on the glint itself
    glints = "".join(
        f'<g transform="translate({rng.random() * WIDTH:.0f} {rng.random() * HEIGHT * 0.45:.0f}) scale({0.8 + rng.random() * 0.8:.2f})">'
        f'<path class="glint" style="animation-duration:{4 + rng.random() * 5:.1f}s;animation-delay:-{rng.random() * 8:.1f}s" '
        'd="M0 -9 L1.2 -1.2 L9 0 L1.2 1.2 L0 9 L-1.2 1.2 L-9 0 L-1.2 -1.2Z" fill="#ffffff"/></g>'
        for _ in range(GLINTS)
    )
    return "\n".join(keyframes), f'<g class="bright">{bright}</g>{glints}', "".join(meteors)


def ridge(rng: random.Random, y: float, amplitude: float, step: int) -> str:
    """A closed path: a jagged skyline at height y, filled down to the bottom."""
    points = [f"M0 {HEIGHT}L0 {y:.0f}"]
    for x in range(0, WIDTH + step, step):
        top = y - amplitude * math.sin(x / 260 + amplitude) - rng.random() * amplitude * 0.35
        points.append(f"L{x} {top:.0f}")
    points.append(f"L{WIDTH} {HEIGHT}Z")
    return "".join(points)


def build(live: bool = False) -> str:
    """The background; with live, the login page's animated version."""
    rng = random.Random(SEED)
    # Its own generator, so the static file stays exactly what it was
    twinkle = random.Random(SEED + 1)
    keyframes, extra_sky, meteors = live_sky(random.Random(SEED + 2)) if live else ("", "", "")
    star_list = []
    for i in range(240):
        attrs = (f'cx="{rng.random() * WIDTH:.0f}" cy="{rng.random() * HEIGHT * 0.6:.0f}" '
                 f'r="{rng.random() ** 3 * 1.8 + 0.3:.2f}" opacity="{0.35 + rng.random() * 0.6:.2f}"')
        if live and i % 3 == 0:
            attrs += (f' class="tw" style="animation-duration:{2.5 + twinkle.random() * 4:.1f}s;'
                      f'animation-delay:-{twinkle.random() * 6:.1f}s"')
        star_list.append(f"<circle {attrs}/>")
    stars = "".join(star_list)
    far = ridge(rng, 600, 55, 40)
    mid = ridge(rng, 690, 42, 32)
    near = ridge(rng, 780, 28, 24)
    rims = []
    for _ in range(24):
        cx, cy, r = rng.random() * WIDTH, 820 + rng.random() * 170, 14 + rng.random() ** 2 * 90
        rims.append(f'<ellipse cx="{cx:.0f}" cy="{cy:.0f}" rx="{r:.0f}" ry="{r * 0.28:.0f}"/>')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" preserveAspectRatio="xMidYMax slice">
<!-- Generated by scripts/build_background.py; edit that, not this. -->
<defs>
<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#05080c"/><stop offset="1" stop-color="#16212c"/></linearGradient>
<linearGradient id="far" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4a5562"/><stop offset="1" stop-color="#2a323c"/></linearGradient>
<linearGradient id="mid" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6b7480"/><stop offset=".25" stop-color="#3a434e"/><stop offset="1" stop-color="#232a33"/></linearGradient>
<linearGradient id="near" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8a929c"/><stop offset=".2" stop-color="#454e59"/><stop offset="1" stop-color="#1a2028"/></linearGradient>
<radialGradient id="earth" cx=".38" cy=".35" r=".7"><stop offset="0" stop-color="#7fd3f2"/><stop offset=".55" stop-color="#2b7fb8"/><stop offset="1" stop-color="#0f3556"/></radialGradient>
<clipPath id="disc"><circle cx="1230" cy="200" r="70"/></clipPath>{LIVE_DEFS if live else ""}
</defs>{LIVE_STYLE + keyframes + "</style>" if live else ""}
<rect width="{WIDTH}" height="{HEIGHT}" fill="url(#sky)"/>
<g fill="#ffffff">{stars}</g>{extra_sky}
<circle cx="1230" cy="200" r="70" fill="url(#earth)"/>
<g clip-path="url(#disc)" fill="#eef6fa" opacity=".75">{CLOUDS_LIVE if live else CLOUDS}</g>
<circle cx="1265" cy="187" r="86" fill="#05080c" opacity=".93" clip-path="url(#disc)"/>
<path d="{far}" fill="url(#far)" opacity=".85"/>
<path d="{mid}" fill="url(#mid)"/>
<path d="{near}" fill="url(#near)"/>
<g fill="#141a21" stroke="#5b6470" stroke-width="2" opacity=".9">{"".join(rims)}</g>{meteors}
</svg>
"""


if __name__ == "__main__":
    for path, live in ((OUT, False), (OUT_LIVE, True)):
        with open(path, "w", encoding="utf-8") as f:
            f.write(build(live))
        print(f"wrote {os.path.normpath(path)}")
