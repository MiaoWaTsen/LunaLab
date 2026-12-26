"""
The lobby's Moon (frontend/photos/moon-nearside-*.jpg) is built by
scripts/build_lobby_moon.py from the 3D Moon's colour map.  These tests check
the projection (centre, north up, east right, the disc filling the square),
that the lobby asks for pictures that are there at the sizes the script
writes, and that what frontend/lobby.html draws over the picture is still on
Tycho.
"""

import math
import os
import re

import numpy as np
from PIL import Image

from scripts.build_lobby_moon import (MASTER, OUT_DIR, SIZES, TYCHO_LAT, TYCHO_LON,
                                      disc_lat_lon, project, tycho_in_picture)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lobby_html():
    with open(os.path.join(ROOT, "frontend", "lobby.html"), encoding="utf-8") as f:
        return f.read()


def test_the_middle_of_the_picture_is_0_n_0_e():
    lat, lon, inside = disc_lat_lon(3)
    assert inside[1, 1]
    assert math.isclose(lat[1, 1], 0, abs_tol=1e-9)
    assert math.isclose(lon[1, 1], 0, abs_tol=1e-9)


def test_north_is_up_and_east_is_on_the_right():
    # Mare Crisium (17° N, 59° E) is high on the right, as seen from Earth;
    # Tycho is low and a little left of the middle
    x, y = project(17.0, 59.1)
    assert x > 0.5 and y < 0.5
    x, y = project(TYCHO_LAT, TYCHO_LON)
    assert x < 0.5 and y > 0.5


def test_a_pixel_s_latitude_and_longitude_project_back_onto_it():
    size = 64
    lat, lon, inside = disc_lat_lon(size)
    for r, c in [(32, 32), (10, 40), (50, 20), (5, 32), (60, 30)]:
        assert inside[r, c]
        x, y = project(lat[r, c], lon[r, c])
        assert math.isclose(x * size, c + 0.5, abs_tol=1e-6)
        assert math.isclose(y * size, r + 0.5, abs_tol=1e-6)


def test_the_disc_fills_the_square_so_the_page_can_clip_it_round():
    _, _, inside = disc_lat_lon(100)
    assert inside[50, 0] and inside[50, 99] and inside[0, 50] and inside[99, 50]
    assert not inside[0, 0] and not inside[99, 99] and not inside[0, 99] and not inside[99, 0]


def test_the_lobby_asks_for_pictures_that_are_there():
    asked = set(re.findall(r"/static/photos/(moon-nearside-\d+\.jpg)", lobby_html()))
    assert asked == set(SIZES)
    for name, size in SIZES.items():
        with Image.open(os.path.join(OUT_DIR, name)) as image:
            assert image.format == "JPEG"
            assert image.size == (size, size)


def test_the_corners_are_night_and_the_middle_is_moon():
    with Image.open(os.path.join(OUT_DIR, "moon-nearside-1200.jpg")) as image:
        v = np.asarray(image.convert("L"), dtype=np.float64)
    assert v[:20, :20].max() < 12 and v[-20:, -20:].max() < 12
    assert v[580:620, 580:620].mean() > 60


def test_the_loop_on_the_lobby_goes_round_tycho():
    html = lobby_html()
    assert MASTER == 2048 and 'viewBox="0 0 2048 2048"' in html
    d = re.search(r'class="hall-pen"[^>]*\sd="([^"]+)"', html).group(1)
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", d)]
    xs, ys = numbers[0::2], numbers[1::2]
    cx, cy, w, h = tycho_in_picture()
    # All the way round the rim, with room to spare, and about centred on it
    assert min(xs) < cx - w / 2 and max(xs) > cx + w / 2
    assert min(ys) < cy - h / 2 and max(ys) > cy + h / 2
    assert abs((min(xs) + max(xs)) / 2 - cx) < w / 2
    assert abs((min(ys) + max(ys)) / 2 - cy) < h / 2


def test_the_lobby_holds_tycho_where_the_picture_has_it():
    html = lobby_html()
    cx, cy, _, _ = tycho_in_picture()
    tx = float(re.search(r"--tx:\s*([\d.]+)", html).group(1))
    ty = float(re.search(r"--ty:\s*([\d.]+)", html).group(1))
    assert math.isclose(tx, cx / MASTER, abs_tol=5e-4)
    assert math.isclose(ty, cy / MASTER, abs_tol=5e-4)
