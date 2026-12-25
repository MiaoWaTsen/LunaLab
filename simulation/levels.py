"""
Research levels: how a total of XP turns into a level.

Level = 1 + floor(sqrt(XP / 100)), so each level asks for more XP than the
one before: Lv1 from 0 XP, Lv2 from 100, Lv3 from 400, Lv4 from 900, Lv5
from 1600.  It lives here, once, for the database (which stores the level
each time XP is awarded) and for the API (which tells a page how far the
next level is, so no page has to copy the formula).
"""

import math

XP_SCALE = 100


def level_for_xp(xp: int) -> int:
    """The level a total of `xp` reaches, never below 1."""
    return 1 + math.isqrt(max(0, xp) // XP_SCALE)


def xp_for_level(level: int) -> int:
    """The XP at which `level` begins."""
    return XP_SCALE * (max(1, level) - 1) ** 2
