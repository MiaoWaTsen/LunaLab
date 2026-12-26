"""
Build the lobby's Moon, frontend/photos/moon-nearside-*.jpg: the near side at
full Moon, as it looks from Earth, from the colour map the 3D Moon already
uses.

    python scripts/build_lobby_moon.py

No download: the source is frontend/textures/moon_color_4k.jpg, the LROC
colour map from NASA's CGI Moon Kit (https://svs.gsfc.nasa.gov/4720; NASA
imagery, public domain), which is in the repository.

The map is equirectangular, centred on 0° longitude, north up.  The picture
is an orthographic view of it from straight above (0° N, 0° E): what an
observer far away on Earth sees, with east (Mare Crisium) on the right.
Libration is left out, and so is shading: the full Moon, lit from behind the
observer, is about as bright at the limb as in the middle.  The picture is
square and the disc fills it, so the page clips it round with
border-radius.  Tone: a little local contrast, so the rays read at screen
size.

Prints where Tycho falls in the picture and the loop drawn round it: the
notes over the picture in frontend/lobby.html use those numbers, and
tests/test_lobby_moon.py checks they still match.
"""

import math
import os
import random

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXTURE = os.path.join(ROOT, "frontend", "textures", "moon_color_4k.jpg")
OUT_DIR = os.path.join(ROOT, "frontend", "photos")
SIZES = {"moon-nearside-2048.jpg": 2048, "moon-nearside-1200.jpg": 1200}
MASTER = 2048
JPEG_QUALITY = 82

MOON_RADIUS_KM = 1737.4
# Tycho (IAU Gazetteer of Planetary Nomenclature); 85 km, as Mission 1 says
TYCHO_LAT, TYCHO_LON = -43.31, -11.36
TYCHO_DIAMETER_KM = 85
LOOP_SEED = 7                  # the hand that draws the loop: same seed, same loop


def project(lat, lon):
    """Where a point on the near side falls, as fractions of the picture's
    side from its top-left corner (east to the right, north up)."""
    la, lo = np.radians(lat), np.radians(lon)
    x = np.cos(la) * np.sin(lo)
    y = np.sin(la)
    return (1 + x) / 2, (1 - y) / 2


def disc_lat_lon(size):
    """Latitude and longitude, in degrees, under the centre of each pixel of
    a size x size picture, and which pixels are on the disc."""
    centres = (np.arange(size) + 0.5) / size * 2 - 1
    x, y = np.meshgrid(centres, -centres)
    r2 = x * x + y * y
    inside = r2 <= 1
    z = np.sqrt(np.clip(1 - r2, 0, None))
    lat = np.degrees(np.arcsin(np.clip(y, -1, 1)))
    lon = np.degrees(np.arctan2(x, z))
    return lat, lon, inside


def rim(lat, lon, diameter_km, points=72):
    """Points on a crater's rim: a small circle on the sphere."""
    ang = diameter_km / 2 / MOON_RADIUS_KM
    la0, lo0 = math.radians(lat), math.radians(lon)
    out = []
    for i in range(points):
        b = 2 * math.pi * i / points
        la = math.asin(math.sin(la0) * math.cos(ang) + math.cos(la0) * math.sin(ang) * math.cos(b))
        lo = lo0 + math.atan2(math.sin(b) * math.sin(ang) * math.cos(la0),
                              math.cos(ang) - math.sin(la0) * math.sin(la))
        out.append((math.degrees(la), math.degrees(lo)))
    return out


def render(size):
    texture = np.asarray(Image.open(TEXTURE).convert("RGB"), dtype=np.float32)
    h, w, _ = texture.shape
    lat, lon, inside = disc_lat_lon(size)
    # Bilinear lookup in the map (longitude wraps, latitude does not)
    u = (lon + 180) / 360 * w - 0.5
    v = np.clip((90 - lat) / 180 * h - 0.5, 0, h - 1)
    u0, v0 = np.floor(u).astype(int), np.floor(v).astype(int)
    fu, fv = (u - u0)[..., None], (v - v0)[..., None]
    u0, u1 = u0 % w, (u0 + 1) % w
    v1 = np.minimum(v0 + 1, h - 1)
    picture = ((texture[v0, u0] * (1 - fu) + texture[v0, u1] * fu) * (1 - fv)
               + (texture[v1, u0] * (1 - fu) + texture[v1, u1] * fu) * fv)
    # A one-pixel ramp at the limb, so its edge is smooth under the page's clip
    centres = (np.arange(size) + 0.5) / size * 2 - 1
    x, y = np.meshgrid(centres, centres)
    edge = np.clip((1 - np.hypot(x, y)) * size / 2, 0, 1)[..., None]
    picture = np.where(inside[..., None], picture, 0) * edge
    image = Image.fromarray(np.round(np.clip(picture, 0, 255)).astype(np.uint8), "RGB")
    return image.filter(ImageFilter.UnsharpMask(radius=size / 340, percent=45, threshold=0))


def loop_path(cx, cy, rx, ry, seed=LOOP_SEED):
    """A loop drawn round (cx, cy) by hand: a little more than one turn,
    its radius wandering, as an SVG path of smooth curves."""
    rng = random.Random(seed)
    turns, steps = 1.13, 40
    start = math.radians(200)
    wobble = [rng.uniform(-0.06, 0.06) for _ in range(6)]
    points = []
    for i in range(steps + 1):
        t = i / steps
        a = start + 2 * math.pi * turns * t
        # Low-frequency wander, and the pen drifting out as it overshoots
        k = 1 + sum(wobble[j] * math.sin((j + 1) * a + j) for j in range(len(wobble))) / 2 + 0.07 * t
        points.append((cx + rx * k * math.cos(a), cy - ry * k * math.sin(a)))
    # Catmull-Rom through the points, as cubic Béziers
    d = [f"M{points[0][0]:.0f} {points[0][1]:.0f}"]
    for i in range(len(points) - 1):
        p0 = points[max(i - 1, 0)]
        p1, p2 = points[i], points[i + 1]
        p3 = points[min(i + 2, len(points) - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d.append(f"C{c1[0]:.0f} {c1[1]:.0f} {c2[0]:.0f} {c2[1]:.0f} {p2[0]:.0f} {p2[1]:.0f}")
    return "".join(d)


def tycho_in_picture(size=MASTER):
    """Tycho's centre and its rim's extent, in pixels of a size x size picture."""
    cx, cy = project(TYCHO_LAT, TYCHO_LON)
    pts = [project(la, lo) for la, lo in rim(TYCHO_LAT, TYCHO_LON, TYCHO_DIAMETER_KM)]
    xs, ys = [p[0] * size for p in pts], [p[1] * size for p in pts]
    return cx * size, cy * size, (max(xs) - min(xs)), (max(ys) - min(ys))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    master = render(MASTER)
    for name, size in SIZES.items():
        out = master if size == MASTER else master.resize((size, size), Image.LANCZOS)
        out.save(os.path.join(OUT_DIR, name), quality=JPEG_QUALITY, optimize=True, progressive=True)
        print(f"wrote frontend/photos/{name} {size}x{size}, "
              f"{os.path.getsize(os.path.join(OUT_DIR, name)) // 1024} KB")
    cx, cy, w, h = tycho_in_picture()
    print(f"in the {MASTER}x{MASTER} picture: Tycho at ({cx:.0f}, {cy:.0f}), "
          f"rim {w:.0f} x {h:.0f} px, i.e. at ({cx / MASTER:.2%}, {cy / MASTER:.2%})")
    print("loop:", loop_path(cx, cy, 2.9 * w / 2, 2.9 * h / 2))


if __name__ == "__main__":
    main()
