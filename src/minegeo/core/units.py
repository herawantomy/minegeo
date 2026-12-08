"""Grade units and contained-metal arithmetic.

Contained metal depends on the grade unit, so every grade carries an explicit unit:

- ``%`` (or ``pct``): metal tonnes = dry tonnes x grade / 100
- ``g/t`` (or ``ppm``): metal grams = dry tonnes x grade
- ``ppb``: metal grams = dry tonnes x grade / 1000

Troy ounces are grams / 31.1034768. A missing grade or mass gives NaN, never zero.
"""

from __future__ import annotations

import numpy as np

GRAMS_PER_TROY_OZ = 31.1034768

# unit -> (factor applied to tonnes x grade, metal unit)
GRADE_UNITS = {
    "%": (0.01, "t"),
    "pct": (0.01, "t"),
    "g/t": (1.0, "g"),
    "ppm": (1.0, "g"),
    "ppb": (0.001, "g"),
}


def check_unit(unit: str) -> str:
    """Return the unit if it is known.

    Raises:
        ValueError: the unit is not one of :data:`GRADE_UNITS`.
    """
    if unit not in GRADE_UNITS:
        raise ValueError(f"unknown grade unit {unit!r}; use one of {sorted(GRADE_UNITS)}")
    return unit


def metal_unit(unit: str) -> str:
    """Unit of contained metal for a grade unit (``t`` for percent, ``g`` for g/t, ppm and ppb)."""
    return GRADE_UNITS[check_unit(unit)][1]


def contained_metal(dry_t, grade, unit: str):
    """Contained metal for dry tonnes and a grade in ``unit``; works on scalars and arrays."""
    factor = GRADE_UNITS[check_unit(unit)][0]
    return np.asarray(dry_t, dtype=float) * np.asarray(grade, dtype=float) * factor


def grade_from_metal(metal, dry_t, unit: str):
    """Inverse of :func:`contained_metal`; NaN where tonnes are zero or missing."""
    factor = GRADE_UNITS[check_unit(unit)][0]
    t = np.asarray(dry_t, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        g = np.asarray(metal, dtype=float) / (t * factor)
    return np.where(t > 0, g, np.nan)


def grams_to_troy_oz(grams):
    """Grams to troy ounces."""
    return np.asarray(grams, dtype=float) / GRAMS_PER_TROY_OZ
