"""
Build the ground the inner pages sit on, frontend/photos/ground-*.jpg: the
southern highlands round the crater Clavius, from the LRO Wide Angle Camera,
darkened so that the white panel stays the brightest thing on the page.

    python scripts/build_ground_photo.py TILE_DIR

TILE_DIR  where the source tiles are kept; missing ones are downloaded into it,
          so a second run works offline and gives the same bytes.

The tiles are the same mosaic as the sign-in photograph's (see
build_login_photo.py), at a coarser level: this photograph is seen only in
the margins beside the panel, and dimmed.  NASA imagery, free of copyright;
credit NASA/GSFC/Arizona State University.

The mosaic is equirectangular, and at Clavius's latitude (about 58.6° S) a
degree of longitude is half a degree of latitude wide, and changes across the
frame.  So the frame is reprojected rather than stretched: every output pixel
is looked up as it would be seen from straight above the frame's centre
(an orthographic view), and craters stay round out to the edges.  Tone:
local contrast lifted, the levels stretched between two percentiles, the
mid-tones pressed down, the top and bottom darkened behind the navbar and
the footer, and the grey tinted towards the site's slate ground.
"""

import math
import os
import sys
import time
import urllib.request

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_login_photo import TILE_URL, tls_context  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "frontend", "photos")
LEVEL = 6                      # 128 x 64 tiles of 256 px: 91 px per degree
TILE_PX = 256
TILE_DEG = 360.0 / 128
MOON_RADIUS_KM = 1737.4

CENTRE_LAT, CENTRE_LON = -58.6, -14.7      # about the middle of Clavius
FRAME_HEIGHT_KM = 420                      # about 14 degrees of latitude
SIZES = {"ground-2400.jpg": (2400, 1350), "ground-1280.jpg": (1280, 720)}
JPEG_QUALITY = 70

# The darkest and lightest the photograph may be: near black, and a slate
# grey well below the white of the panel (both a little blue, like --ground)
SHADOW = np.array([12, 15, 19], dtype=np.float64)
LIGHT = np.array([102, 111, 123], dtype=np.float64)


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


def lat_lon_grid(width, height):
    """Latitude and longitude (degrees) of every output pixel, seen from
    straight above the centre (inverse orthographic projection)."""
    km_per_px = FRAME_HEIGHT_KM / height
    x = (np.arange(width) + 0.5 - width / 2) * km_per_px / MOON_RADIUS_KM
    y = (height / 2 - np.arange(height) - 0.5) * km_per_px / MOON_RADIUS_KM
    x, y = np.meshgrid(x, y)
    rho = np.hypot(x, y)
    c = np.arcsin(np.clip(rho, 0, 1))
    phi0, lam0 = math.radians(CENTRE_LAT), math.radians(CENTRE_LON)
    with np.errstate(invalid="ignore", divide="ignore"):
        lat = np.arcsin(np.cos(c) * math.sin(phi0) + np.where(rho > 0, y * np.sin(c) * math.cos(phi0) / rho, 0))
    lon = lam0 + np.arctan2(x * np.sin(c), rho * np.cos(c) * math.cos(phi0) - y * np.sin(c) * math.sin(phi0))
    return np.degrees(lat), np.degrees(lon)


def reproject(tile_dir, width, height):
    """The frame, sampled from the stitched tiles (bilinear)."""
    lat, lon = lat_lon_grid(width, height)
    row0, row1 = int((90 - lat.max()) // TILE_DEG), int((90 - lat.min()) // TILE_DEG)
    col0, col1 = int((lon.min() + 180) // TILE_DEG), int((lon.max() + 180) // TILE_DEG)
    sheet = Image.new("L", ((col1 - col0 + 1) * TILE_PX, (row1 - row0 + 1) * TILE_PX))
    for row in range(row0, row1 + 1):
        for col in range(col0, col1 + 1):
            sheet.paste(tile(tile_dir, row, col), ((col - col0) * TILE_PX, (row - row0) * TILE_PX))
    s = np.asarray(sheet, dtype=np.float64)
    fx = (lon + 180) / TILE_DEG * TILE_PX - col0 * TILE_PX - 0.5
    fy = (90 - lat) / TILE_DEG * TILE_PX - row0 * TILE_PX - 0.5
    x0 = np.clip(np.floor(fx).astype(int), 0, s.shape[1] - 2)
    y0 = np.clip(np.floor(fy).astype(int), 0, s.shape[0] - 2)
    ax, ay = np.clip(fx - x0, 0, 1), np.clip(fy - y0, 0, 1)
    v = ((1 - ax) * (1 - ay) * s[y0, x0] + ax * (1 - ay) * s[y0, x0 + 1]
         + (1 - ax) * ay * s[y0 + 1, x0] + ax * ay * s[y0 + 1, x0 + 1])
    print(f"{(row1 - row0 + 1) * (col1 - col0 + 1)} tiles, "
          f"latitude {lat.min():.1f} to {lat.max():.1f}, longitude {lon.min():.1f} to {lon.max():.1f}")
    return Image.fromarray(np.round(v).astype(np.uint8), "L")


def tone(image):
    """Local contrast, levels, darker mid-tones and ends, the slate tint."""
    image = image.filter(ImageFilter.UnsharpMask(radius=40, percent=40, threshold=0))
    v = np.asarray(image, dtype=np.float64)
    lo, hi = np.percentile(v, [0.5, 99.7])
    v = np.clip((v - lo) / (hi - lo), 0, 1) ** 1.5
    h = v.shape[0]
    t = (np.arange(h) + 0.5) / h
    # Darker under the navbar and a page's intro (top), and behind the footer
    ends = 1 - 0.62 * np.clip((0.3 - t) / 0.3, 0, 1) ** 1.3 - 0.6 * np.clip((t - 0.7) / 0.3, 0, 1) ** 1.4
    v *= ends[:, None]
    rgb = SHADOW + v[..., None] * (LIGHT - SHADOW)
    return Image.fromarray(np.round(rgb).astype(np.uint8), "RGB")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    tile_dir = sys.argv[1]
    os.makedirs(tile_dir, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    big_w, big_h = SIZES["ground-2400.jpg"]
    master = tone(reproject(tile_dir, big_w, big_h))
    for name, size in SIZES.items():
        out = master if size == master.size else master.resize(size, Image.LANCZOS)
        out.save(os.path.join(OUT_DIR, name), quality=JPEG_QUALITY, optimize=True, progressive=True)
        print(f"wrote frontend/photos/{name} {size[0]}x{size[1]}, "
              f"{os.path.getsize(os.path.join(OUT_DIR, name)) // 1024} KB")


if __name__ == "__main__":
    main()
