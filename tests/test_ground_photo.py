"""
The inner pages' ground (frontend/photos/ground-*.jpg) is built by
scripts/build_ground_photo.py from NASA tiles, which these tests do not
download: they check the projection that keeps the craters round, and that
the stylesheet asks for files that are there, at the sizes the script writes.
"""

import math
import os
import re

import numpy as np
from PIL import Image

from scripts.build_ground_photo import (CENTRE_LAT, CENTRE_LON, FRAME_HEIGHT_KM,
                                        MOON_RADIUS_KM, OUT_DIR, SIZES, lat_lon_grid)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def great_circle_km(lat1, lon1, lat2, lon2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    cos_d = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return MOON_RADIUS_KM * math.acos(min(1.0, cos_d))


def test_the_middle_pixel_is_the_centre():
    lat, lon = lat_lon_grid(3, 3)
    assert math.isclose(lat[1, 1], CENTRE_LAT, abs_tol=1e-9)
    assert math.isclose(lon[1, 1], CENTRE_LON, abs_tol=1e-9)


def test_the_frame_is_as_tall_as_it_says():
    height = 1350
    lat, lon = lat_lon_grid(3, height)
    # Down the middle column, top pixel centre to bottom pixel centre.  The
    # frame is FRAME_HEIGHT_KM tall on the picture plane; on the curved ground
    # under it that is an arc a quarter of a percent longer.
    span = great_circle_km(lat[0, 1], lon[0, 1], lat[-1, 1], lon[-1, 1])
    half = (FRAME_HEIGHT_KM - FRAME_HEIGHT_KM / height) / 2
    assert math.isclose(span, 2 * MOON_RADIUS_KM * math.asin(half / MOON_RADIUS_KM), rel_tol=1e-6)
    assert math.isclose(span, FRAME_HEIGHT_KM, rel_tol=0.005)


def test_a_pixel_is_as_wide_as_it_is_tall_so_craters_stay_round():
    # At 58° S the source mosaic's pixels are about half as wide as they are
    # tall; after reprojection a step right and a step down cover the same
    # ground, in the middle and out at the corners alike
    width, height = 2400, 1350
    lat, lon = lat_lon_grid(width, height)
    for r, c in [(height // 2, width // 2), (5, 5), (height - 6, width - 6), (5, width - 6)]:
        across = great_circle_km(lat[r, c], lon[r, c], lat[r, c + 1], lon[r, c + 1])
        down = great_circle_km(lat[r, c], lon[r, c], lat[r + 1, c], lon[r + 1, c])
        assert math.isclose(across, down, rel_tol=0.08), (r, c, across, down)


def test_north_is_up():
    lat, _ = lat_lon_grid(3, 101)
    assert np.all(np.diff(lat[:, 1]) < 0)


def test_the_stylesheet_asks_for_photos_that_are_there():
    with open(os.path.join(ROOT, "frontend", "styles.css"), encoding="utf-8") as f:
        css = f.read()
    asked = set(re.findall(r"url\('photos/(ground-\d+\.jpg)", css))
    assert asked == set(SIZES)
    for name, size in SIZES.items():
        with Image.open(os.path.join(OUT_DIR, name)) as image:
            assert image.format == "JPEG"
            assert image.size == size
