"""
Draws the flat illustrations on the home page (frontend/illustrations/*.svg).

They stand in for unDraw illustrations (https://undraw.co), in the same
manner: flat shapes, a dark ink, light greys, people in plain clothes, and
one accent colour.  The accent is the home page's impact orange, the colour
unDraw lets you pick, so a downloaded unDraw file set to it drops in beside
these.  A displacement filter wobbles every edge a little, so the shapes
read as drawn by hand rather than set with a ruler.

    python3 scripts/build_illustrations.py      # rewrites the files

tests/test_illustrations.py checks the files are what this script draws.
"""

import math
import os

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "frontend", "illustrations")

W, H = 480, 300
ACC = "#f07d2a"
INK = "#3f3d56"
HAIR = "#2f2e41"
SKIN = "#ffb8b8"
GREY = "#e6e6e6"
LIGHT = "#f2f2f2"
CRATER = "#d4d4d4"


def f(v):
    """A number as SVG text: short, no trailing zeros."""
    return f"{v:.1f}".rstrip("0").rstrip(".")


def ground(cx=240, rx=220, y=272):
    return [f'<ellipse cx="{f(cx)}" cy="{f(y)}" rx="{f(rx)}" ry="9" fill="{GREY}"/>']


def stars(points):
    return [f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(r)}" fill="{c}"/>' for x, y, r, c in points]


def limb(x0, y0, x1, y1, colour, width=9):
    return (f'<line x1="{f(x0)}" y1="{f(y0)}" x2="{f(x1)}" y2="{f(y1)}" stroke="{colour}" '
            f'stroke-width="{width}" stroke-linecap="round"/>')


def person(x, feet, hands, shirt=INK, suit=False):
    """
    A standing figure, feet on y = feet.  `hands` lists where the two hands
    are; each arm runs from its shoulder to its hand.  With suit, an
    astronaut: white suit, helmet with an accent visor, a backpack.
    """
    body = LIGHT if suit else shirt
    legs = LIGHT if suit else HAIR
    edge = f' stroke="{INK}" stroke-width="2"' if suit else ""
    top, head_y = feet - 132, feet - 150
    out = []
    if suit:
        out.append(f'<rect x="{f(x - 26)}" y="{f(top + 6)}" width="16" height="46" rx="4" fill="{INK}"/>')
    out += [
        f'<rect x="{f(x - 13)}" y="{f(feet - 72)}" width="11" height="70" rx="4" fill="{legs}"{edge}/>',
        f'<rect x="{f(x + 2)}" y="{f(feet - 72)}" width="11" height="70" rx="4" fill="{legs}"{edge}/>',
        f'<ellipse cx="{f(x - 9)}" cy="{f(feet - 2)}" rx="10" ry="5" fill="{HAIR}"/>',
        f'<ellipse cx="{f(x + 10)}" cy="{f(feet - 2)}" rx="10" ry="5" fill="{HAIR}"/>',
        f'<rect x="{f(x - 19)}" y="{f(top)}" width="38" height="66" rx="12" fill="{body}"{edge}/>',
    ]
    shoulders = [(x - 14, top + 10), (x + 14, top + 10)]
    for (sx, sy), (hx, hy) in zip(shoulders, hands):
        if suit:
            out.append(limb(sx, sy, hx, hy, INK, 12))
        out.append(limb(sx, sy, hx, hy, body, 9))
        out.append(f'<circle cx="{f(hx)}" cy="{f(hy)}" r="5" fill="{LIGHT if suit else SKIN}"'
                   f'{edge if suit else ""}/>')
    if suit:
        out += [
            f'<circle cx="{f(x)}" cy="{f(head_y)}" r="20" fill="{LIGHT}" stroke="{INK}" stroke-width="2"/>',
            f'<rect x="{f(x - 12)}" y="{f(head_y - 9)}" width="25" height="16" rx="8" fill="{ACC}"/>',
            f'<rect x="{f(x - 7)}" y="{f(head_y - 6)}" width="7" height="4" rx="2" fill="#ffffff" opacity="0.7"/>',
        ]
    else:
        out += [
            f'<circle cx="{f(x)}" cy="{f(head_y)}" r="16" fill="{SKIN}"/>',
            f'<path d="M{f(x - 17)} {f(head_y - 1)} a17 17 0 0 1 34 0 q-9 -7 -17 -5 q-9 -1 -17 5z" fill="{HAIR}"/>',
        ]
    return out


def moon(cx, cy, r, craters):
    out = [f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r)}" fill="{GREY}"/>']
    out += [f'<circle cx="{f(cx + dx * r)}" cy="{f(cy + dy * r)}" r="{f(s * r)}" fill="{CRATER}"/>'
            for dx, dy, s in craters]
    return out


def panel(x, y, w, h, stroke=INK):
    return f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="6" fill="#ffffff" stroke="{stroke}" stroke-width="2.5"/>'


def bar(x, y, w, colour=GREY, h=6):
    return f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{h}" rx="{h / 2:g}" fill="{colour}"/>'


SKY = [(40, 40, 2, ACC), (90, 22, 1.5, INK), (200, 30, 2, INK), (450, 40, 2.5, ACC),
       (430, 110, 1.5, INK), (25, 120, 1.5, INK), (170, 70, 1.5, ACC)]


def scene_moon():
    """An astronaut points at the spot marked on a Moon globe."""
    tx, ty = 326, 150
    return (ground() + stars(SKY)
            + [f'<rect x="296" y="228" width="8" height="36" fill="{INK}"/>',
               f'<ellipse cx="300" cy="266" rx="42" ry="7" fill="{INK}"/>']
            + moon(300, 138, 95, [(-0.32, -0.3, 0.19), (0.37, 0.33, 0.15), (0.1, -0.52, 0.1),
                                  (-0.42, 0.42, 0.12), (0.55, -0.2, 0.08), (-0.05, 0.62, 0.07)])
            + [f'<path d="M190 128 Q255 70 {tx - 14} {ty - 8}" fill="none" stroke="{ACC}" '
               f'stroke-width="3" stroke-dasharray="7 6"/>',
               f'<circle cx="{tx}" cy="{ty}" r="13" fill="none" stroke="{ACC}" stroke-width="3.5"/>',
               limb(tx - 22, ty, tx - 15, ty, ACC, 3), limb(tx + 15, ty, tx + 22, ty, ACC, 3),
               limb(tx, ty - 22, tx, ty - 15, ACC, 3), limb(tx, ty + 15, tx, ty + 22, ACC, 3),
               f'<circle cx="{tx}" cy="{ty}" r="4" fill="{ACC}"/>']
            + person(130, 268, [(110, 190), (186, 130)], suit=True))


def scene_experiment():
    """A crater profile on a screen, an impactor about to land, sliders below."""
    out = ground() + [
        f'<rect x="306" y="208" width="18" height="44" fill="{INK}"/>',
        f'<rect x="276" y="250" width="78" height="9" rx="3" fill="{INK}"/>',
        panel(190, 34, 250, 178),
        f'<path d="M210 130 H270 Q286 118 300 140 Q325 186 350 140 Q364 118 380 130 H420 V168 H210Z" '
        f'fill="{GREY}"/>',
        f'<path d="M210 130 H270 Q286 118 300 140 Q325 186 350 140 Q364 118 380 130 H420" '
        f'fill="none" stroke="{ACC}" stroke-width="4" stroke-linecap="round"/>',
        limb(268, 52, 300, 84, INK, 2.5), limb(282, 46, 310, 74, INK, 2.5),
        f'<circle cx="320" cy="90" r="9" fill="{INK}"/>',
    ]
    for i, (y, at) in enumerate([(178, 262), (194, 300)]):
        out += [bar(210, y - 3, 140), f'<circle cx="{at}" cy="{y}" r="6" fill="{ACC if i == 0 else INK}"/>']
    out += [bar(370, 175, 50, ACC, 8), bar(370, 190, 34, GREY, 8)]
    return out + person(110, 268, [(92, 196), (186, 120)], shirt=ACC)


def scene_challenges():
    """A rock flying into the bullseye; someone cheering."""
    out = ground() + stars(SKY[:4]) + [
        f'<circle cx="320" cy="150" r="92" fill="{LIGHT}" stroke="{INK}" stroke-width="2.5"/>',
        f'<circle cx="320" cy="150" r="64" fill="#ffffff" stroke="{INK}" stroke-width="2"/>',
        f'<circle cx="320" cy="150" r="38" fill="{ACC}"/>',
        f'<circle cx="320" cy="150" r="13" fill="#ffffff"/>',
        limb(196, 44, 252, 98, INK, 3), limb(214, 30, 262, 78, INK, 3), limb(180, 64, 236, 112, INK, 3),
        f'<path d="M292 110 l16 -8 l14 10 l-2 18 l-16 6 l-14 -10z" fill="{INK}"/>',
        f'<path d="M418 214 h32 v10 q0 22 -16 24 q-16 -2 -16 -24z" fill="{ACC}"/>',
        f'<rect x="428" y="246" width="12" height="12" fill="{ACC}"/>',
        f'<rect x="420" y="258" width="28" height="7" rx="2" fill="{INK}"/>',
    ]
    return out + person(110, 268, [(80, 100), (140, 100)], shirt=INK)


def scene_case_study():
    """A telescope catches the flash on the Moon; a photo of the crater it left."""
    out = ground() + stars(SKY) + moon(360, 92, 58, [(-0.35, -0.2, 0.2), (0.3, 0.4, 0.16), (0.42, -0.36, 0.1)])
    flash = " ".join(f"{f(338 + (13 if i % 2 == 0 else 5) * math.cos(i * math.pi / 6))},"
                     f"{f(108 + (13 if i % 2 == 0 else 5) * math.sin(i * math.pi / 6))}" for i in range(12))
    out += [
        f'<polygon points="{flash}" fill="{ACC}"/>', f'<circle cx="338" cy="108" r="3.5" fill="#ffffff"/>',
        f'<g transform="rotate(-32 180 170)"><rect x="140" y="158" width="120" height="26" rx="5" fill="{INK}"/>'
        f'<rect x="254" y="153" width="14" height="36" rx="3" fill="{ACC}"/>'
        f'<rect x="122" y="164" width="20" height="14" rx="3" fill="{INK}"/></g>',
        limb(190, 184, 164, 266, INK, 4), limb(190, 184, 218, 266, INK, 4), limb(190, 184, 190, 266, INK, 4),
        panel(330, 176, 118, 84),
        f'<ellipse cx="389" cy="220" rx="34" ry="13" fill="{GREY}"/>',
        f'<ellipse cx="389" cy="222" rx="22" ry="7" fill="{CRATER}"/>',
        bar(342, 246, 60),
    ]
    return out + person(84, 268, [(70, 196), (128, 160)], shirt=ACC)


def scene_inference():
    """Candidate impactors above a crater, a lens on the crater, odds for each."""
    out = ground() + [
        f'<ellipse cx="190" cy="232" rx="118" ry="28" fill="{GREY}"/>',
        f'<ellipse cx="190" cy="236" rx="84" ry="16" fill="{CRATER}"/>',
    ]
    for (x, y, r), dash in zip([(70, 60, 7), (112, 38, 11), (160, 66, 15)], ["", ' stroke-dasharray="4 4"', ""]):
        out.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="none" stroke="{INK}" stroke-width="3"{dash}/>')
    out += [
        f'<path d="M190 200 Q170 140 162 92" fill="none" stroke="{ACC}" stroke-width="3" stroke-dasharray="7 6"/>',
        f'<path d="M154 100 l8 -12 l8 12" fill="none" stroke="{ACC}" stroke-width="3" stroke-linecap="round"/>',
        f'<circle cx="220" cy="186" r="40" fill="#ffffff" fill-opacity="0.45" stroke="{INK}" stroke-width="8"/>',
        limb(250, 214, 284, 248, INK, 13),
        panel(318, 40, 132, 150),
    ]
    for i, h in enumerate([40, 96, 70, 28]):
        out.append(f'<rect x="{f(336 + i * 27)}" y="{f(172 - h)}" width="18" height="{h}" '
                   f'fill="{ACC if i == 1 else GREY}"/>')
    return out + [limb(332, 172, 438, 172, INK, 2)]


def scene_batch():
    """A list of craters being worked through, a progress bar, a clock."""
    out = ground() + [panel(158, 26, 196, 216), panel(148, 34, 196, 216), panel(138, 42, 196, 216)]
    for i in range(5):
        y = 76 + i * 34
        done = i < 3
        out.append(f'<circle cx="162" cy="{y}" r="10" fill="{ACC if done else "#ffffff"}" '
                   f'stroke="{ACC if done else INK}" stroke-width="2"/>')
        if done:
            out.append(f'<path d="M157 {y} l4 4 l7 -8" fill="none" stroke="#ffffff" stroke-width="2.5" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>')
        out.append(bar(182, y - 3, 120 - 18 * (i % 3)))
    out += [bar(138, 256, 196, GREY, 9), bar(138, 256, 118, ACC, 9),
            f'<circle cx="420" cy="66" r="32" fill="#ffffff" stroke="{INK}" stroke-width="4"/>',
            limb(420, 66, 420, 46, INK, 4), limb(420, 66, 436, 74, ACC, 4)]
    return out + person(410, 268, [(396, 196), (350, 140)], shirt=INK)


def scene_surface_age():
    """A patch of plain peppered with craters under an hourglass."""
    out = [f'<polygon points="60,206 240,150 420,206 240,262" fill="{GREY}"/>']
    for x, y, r in [(150, 200, 18), (230, 176, 12), (300, 196, 22), (220, 228, 10), (340, 220, 8),
                    (120, 210, 6), (270, 240, 7), (190, 186, 6), (360, 198, 6), (250, 206, 5)]:
        out += [f'<ellipse cx="{x}" cy="{y}" rx="{r}" ry="{f(r * 0.42)}" fill="{CRATER}"/>',
                f'<ellipse cx="{x}" cy="{f(y + r * 0.08)}" rx="{f(r * 0.6)}" ry="{f(r * 0.22)}" fill="#c4c4c4"/>']
    out += [
        f'<rect x="210" y="14" width="60" height="9" rx="3" fill="{INK}"/>',
        f'<rect x="210" y="120" width="60" height="9" rx="3" fill="{INK}"/>',
        f'<path d="M216 23 H264 L244 72 L264 120 H216 L236 72Z" fill="#ffffff" stroke="{INK}" stroke-width="3"/>',
        f'<path d="M225 38 H255 L240 66Z" fill="{ACC}"/>',
        f'<path d="M222 120 H258 L240 100Z" fill="{ACC}"/>',
        limb(240, 70, 240, 100, ACC, 2),
    ]
    return stars(SKY) + out


def scene_equilibrium():
    """Counts that bend from a steep line to a shallower one; a saturated field."""
    out = ground() + [limb(70, 30, 70, 244, INK, 3), limb(70, 244, 290, 244, INK, 3)]
    for i in range(14):
        t = i / 13
        x = 86 + t * 196
        y = 50 + (t * 2 * 100 if t < 0.5 else 100 + (t - 0.5) * 2 * 62)
        y += 7 * math.sin(i * 2.3)
        out.append(f'<circle cx="{f(x)}" cy="{f(y)}" r="5" fill="{ACC}"/>')
    out += [f'<path d="M86 50 L184 150 L282 212" fill="none" stroke="{INK}" stroke-width="2.5" '
            f'stroke-dasharray="6 5"/>',
            f'<circle cx="390" cy="146" r="82" fill="{GREY}"/>']
    for x, y, r in [(360, 110, 30), (412, 128, 24), (380, 176, 34), (432, 182, 16), (340, 160, 14),
                    (400, 92, 13), (350, 206, 12), (436, 150, 10), (322, 128, 9), (390, 140, 8)]:
        out.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{CRATER}" stroke="#bdbdbd" stroke-width="2"/>')
    return out


def scene_history():
    """A stack of past experiments, one of them picked out."""
    out = ground() + [
        f'<circle cx="80" cy="52" r="24" fill="none" stroke="{ACC}" stroke-width="4"/>',
        f'<path d="M80 38 V52 L90 60" fill="none" stroke="{ACC}" stroke-width="4" stroke-linecap="round"/>',
        f'<path d="M52 36 l4 12 l12 -4" fill="none" stroke="{ACC}" stroke-width="4" stroke-linecap="round"/>',
    ]
    for i, y in enumerate([36, 110, 184]):
        picked = i == 1
        out += [panel(214, y, 230, 60, ACC if picked else INK),
                f'<rect x="226" y="{y + 12}" width="48" height="36" rx="3" fill="{ACC if picked else GREY}"/>',
                f'<path d="M230 {y + 42} l10 -10 l10 6 l18 -18" fill="none" stroke="#ffffff" stroke-width="2.5"/>',
                bar(288, y + 18, 120), bar(288, y + 34, 80)]
    return out + person(120, 268, [(104, 196), (206, 142)], shirt=ACC)


SCENES = {
    "moon": scene_moon, "experiment": scene_experiment, "challenges": scene_challenges,
    "case-study": scene_case_study, "inference": scene_inference, "batch": scene_batch,
    "surface-age": scene_surface_age, "equilibrium": scene_equilibrium, "history": scene_history,
}


def build(name):
    body = "\n  ".join(SCENES[name]())
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img">\n'
            f'  <!-- Drawn by scripts/build_illustrations.py -->\n'
            f'  <defs><filter id="hand" x="-5%" y="-5%" width="110%" height="110%">'
            f'<feTurbulence type="fractalNoise" baseFrequency="0.035" numOctaves="2" seed="{len(name)}"/>'
            f'<feDisplacementMap in="SourceGraphic" scale="3.5"/></filter></defs>\n'
            f'  <g filter="url(#hand)">\n  {body}\n  </g>\n</svg>\n')


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for name in SCENES:
        with open(os.path.join(OUT_DIR, f"{name}.svg"), "w") as fh:
            fh.write(build(name))
    print(f"wrote {len(SCENES)} illustrations to {OUT_DIR}")


if __name__ == "__main__":
    main()
