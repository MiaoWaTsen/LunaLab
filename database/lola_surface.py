"""
LOLA elevation — the real-data LunarSurfaceProvider, read from a file.

terrain/lunar_surface.py declares the provider interface and the procedural
fallback, which only compute.  This one loads NASA's LOLA LDEM_4 grid from
disk, so it is an adapter and lives here: the terrain package does not know
where elevation data comes from.

    - LOLA GDR: Smith, D. E. et al. (2010). "The Lunar Orbiter Laser
      Altimeter investigation on the Lunar Reconnaissance Orbiter mission,"
      Space Sci. Rev., 150, 209–241.  Product LDEM_4 from the PDS
      Geosciences Node (NASA public domain).
"""

import os

import numpy as np

from terrain.lunar_surface import LunarSurfaceProvider

# The grid ships with the terrain package (README, data sources)
LOLA_DATA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "terrain", "data", "lola_ldem4_m.npy")


class LolaSurfaceProvider(LunarSurfaceProvider):
    """
    Lunar elevation from the LOLA LDEM_4 grid (real laser-altimeter data).

    The stored array is int16 metres, shape (720, 1440): rows run from
    90°N to 90°S, columns from 180°W to 180°E, 0.25° per pixel, values at
    pixel centres.  Elevations are bilinearly interpolated, wrapping in
    longitude.
    """

    PIXELS_PER_DEGREE = 4

    def __init__(self, path: str = LOLA_DATA_PATH):
        self._heights = np.load(path).astype(np.float32)
        rows, cols = self._heights.shape
        if (rows, cols) != (180 * self.PIXELS_PER_DEGREE, 360 * self.PIXELS_PER_DEGREE):
            raise ValueError(f"Unexpected LOLA grid shape {self._heights.shape}")
        self._texture_cache: dict[tuple, np.ndarray] = {}

    def _sample(self, lat, lon):
        """Bilinear sample at arrays of lat/lon (degrees)."""
        ppd = self.PIXELS_PER_DEGREE
        rows, cols = self._heights.shape
        r = np.clip((90.0 - np.asarray(lat)) * ppd - 0.5, 0, rows - 1)
        c = (np.asarray(lon) + 180.0) * ppd - 0.5
        r0 = np.floor(r).astype(int)
        r1 = np.minimum(r0 + 1, rows - 1)
        c0 = np.floor(c).astype(int)
        fr, fc = r - r0, c - c0
        c0w, c1w = c0 % cols, (c0 + 1) % cols
        h = self._heights
        top = h[r0, c0w] * (1 - fc) + h[r0, c1w] * fc
        bottom = h[r1, c0w] * (1 - fc) + h[r1, c1w] * fc
        return top * (1 - fr) + bottom * fr

    def get_elevation(self, latitude: float, longitude: float) -> float:
        self.validate_coordinates(latitude, longitude)
        return round(float(self._sample(latitude, longitude)), 1)

    def get_terrain_texture(self, width: int = 2048, height: int = 1024) -> np.ndarray:
        key = (width, height)
        if key not in self._texture_cache:
            lons = (np.arange(width) + 0.5) / width * 360.0 - 180.0
            lats = 90.0 - (np.arange(height) + 0.5) / height * 180.0
            lon_grid, lat_grid = np.meshgrid(lons, lats)
            elev = self._sample(lat_grid, lon_grid)
            lo, hi = self._heights.min(), self._heights.max()
            self._texture_cache[key] = (np.clip((elev - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)
        return self._texture_cache[key]

    def get_provider_name(self) -> str:
        return "NASA LRO LOLA LDEM_4 (real laser altimetry, 4 px/deg)"

    def is_real_data(self) -> bool:
        return True
