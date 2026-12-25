"""
Build the login page's photograph, frontend/photos/copernicus-*.jpg: the crater
Copernicus seen from straight above, from the LRO Wide Angle Camera.

    python scripts/build_login_photo.py TILE_DIR

TILE_DIR  where the source tiles are kept; missing ones are downloaded into it,
          so a second run works offline and gives the same bytes.

The tiles are the LROC WAC global morphology mosaic (about 100 m per pixel,
taken with the Sun low enough to show relief) as NASA's Moon Trek serves it:
    https://trek.nasa.gov/tiles/Moon/EQ/LRO_WAC_Mosaic_Global_303ppd_v02/1.0.0/
NASA imagery, free of copyright; credit NASA/GSFC/Arizona State University.

The frame is 16:9 with the crater a little right of centre, so the sign-in
form has the darker ground on the left.  The mosaic is equirectangular; at
Copernicus's latitude a degree of longitude is cos(9.6°) of a degree of
latitude, so the columns are narrowed by that factor and the crater stays
round.  Tone: the levels are stretched between two percentiles, the
mid-tones darkened, local contrast lifted (large-radius unsharp mask) so the
terraces and peaks read at screen size, and the edges darkened.  The output
is greyscale, like the camera's.

Prints where the crater falls in the frame: the annotation drawn over the
photograph in frontend/login.html uses those numbers.
"""

import math
import os
import ssl
import sys
import time
import urllib.request

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "frontend", "photos")
TILE_URL = ("https://trek.nasa.gov/tiles/Moon/EQ/LRO_WAC_Mosaic_Global_303ppd_v02/1.0.0/"
            "default/default028mm/{level}/{row}/{col}.jpg")
LEVEL = 8                      # 512 x 256 tiles of 256 px: 364 px per degree
TILE_PX = 256
TILE_DEG = 360.0 / 512
KM_PER_DEG = 2 * math.pi * 1737.4 / 360     # along a meridian

# Copernicus (IAU Gazetteer of Planetary Nomenclature)
CRATER_LAT, CRATER_LON = 9.62, -20.08
CRATER_DIAMETER_KM = 93

LAT_SPAN = 4.8                 # degrees of latitude the frame covers
ASPECT = 16 / 9
CRATER_AT = (0.66, 0.50)       # where the crater centre sits in the frame
SIZES = {"copernicus-2880.jpg": (2880, 1620), "copernicus-1600.jpg": (1600, 900)}
JPEG_QUALITY = 80


def frame():
    """The frame's edges in degrees: (lat_top, lat_bottom, lon_left, lon_right)."""
    lon_span = LAT_SPAN * ASPECT / math.cos(math.radians(CRATER_LAT))
    lat_top = CRATER_LAT + LAT_SPAN * CRATER_AT[1]
    lon_left = CRATER_LON - lon_span * CRATER_AT[0]
    return lat_top, lat_top - LAT_SPAN, lon_left, lon_left + lon_span


def tls_context():
    """The system's certificates, or certifi's where Python has none of its own
    (python.org's macOS build ships without them)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def tile(tile_dir, row, col):
    path = os.path.join(tile_dir, f"{LEVEL}_{row}_{col}.jpg")
    if not os.path.exists(path):
        url = TILE_URL.format(level=LEVEL, row=row, col=col)
        request = urllib.request.Request(url, headers={"User-Agent": "LunaLab build script"})
        with urllib.request.urlopen(request, timeout=30, context=tls_context()) as response:
            data = response.read()
        with open(path + ".part", "wb") as f:
            f.write(data)
        os.replace(path + ".part", path)
        time.sleep(0.1)        # a light touch on a public server
    return Image.open(path).convert("L")


def mosaic(tile_dir):
    """The frame cut from the stitched tiles, at the mosaic's own resolution."""
    lat_top, lat_bottom, lon_left, lon_right = frame()
    row0, row1 = int((90 - lat_top) // TILE_DEG), int((90 - lat_bottom) // TILE_DEG)
    col0, col1 = int((lon_left + 180) // TILE_DEG), int((lon_right + 180) // TILE_DEG)
    sheet = Image.new("L", ((col1 - col0 + 1) * TILE_PX, (row1 - row0 + 1) * TILE_PX))
    for row in range(row0, row1 + 1):
        for col in range(col0, col1 + 1):
            sheet.paste(tile(tile_dir, row, col), ((col - col0) * TILE_PX, (row - row0) * TILE_PX))
    px_per_deg = TILE_PX / TILE_DEG
    left = (lon_left + 180 - col0 * TILE_DEG) * px_per_deg
    top = (90 - lat_top - row0 * TILE_DEG) * px_per_deg
    right = left + (lon_right - lon_left) * px_per_deg
    bottom = top + (lat_top - lat_bottom) * px_per_deg
    return sheet.crop(tuple(round(v) for v in (left, top, right, bottom)))


def tone(image):
    """Levels, darker mid-tones, local contrast, darker edges."""
    image = image.filter(ImageFilter.UnsharpMask(radius=60, percent=45, threshold=0))
    v = np.asarray(image, dtype=np.float64)
    lo, hi = np.percentile(v, [0.5, 99.8])
    v = np.clip((v - lo) / (hi - lo), 0, 1) ** 1.35
    h, w = v.shape
    y, x = np.mgrid[0:h, 0:w]
    # Distance from the crater, in frame heights: light falls off past the rim
    d = np.hypot((x / w - CRATER_AT[0]) * w / h, y / h - CRATER_AT[1])
    v *= 1 - 0.45 * np.clip((d - 0.42) / 0.75, 0, 1) ** 1.4
    return Image.fromarray(np.round(v * 255).astype(np.uint8), "L")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    tile_dir = sys.argv[1]
    os.makedirs(tile_dir, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    raw = mosaic(tile_dir)
    # Square pixels: narrow the columns by cos(latitude), then cut to 16:9
    width = round(raw.width * math.cos(math.radians(CRATER_LAT)))
    raw = raw.resize((width, raw.height), Image.LANCZOS)
    big_w, big_h = SIZES["copernicus-2880.jpg"]
    master = tone(raw.resize((big_w, big_h), Image.LANCZOS))
    for name, size in SIZES.items():
        out = master if size == master.size else master.resize(size, Image.LANCZOS)
        out.save(os.path.join(OUT_DIR, name), quality=JPEG_QUALITY, optimize=True, progressive=True)
        print(f"wrote frontend/photos/{name} {size[0]}x{size[1]}, "
              f"{os.path.getsize(os.path.join(OUT_DIR, name)) // 1024} KB")
    px_per_km = big_h / (LAT_SPAN * KM_PER_DEG)
    print(f"in the {big_w}x{big_h} frame: crater centre at "
          f"({CRATER_AT[0] * big_w:.0f}, {CRATER_AT[1] * big_h:.0f}), "
          f"{CRATER_DIAMETER_KM} km = {CRATER_DIAMETER_KM * px_per_km:.0f} px across")


if __name__ == "__main__":
    main()
