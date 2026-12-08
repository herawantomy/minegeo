"""Unit conversions and element-to-compound (oxide, sulphide, carbonate) factors.

Two kinds of conversion, matching the two kinds found in drillhole-database conversion tables:

- **Unit** (:func:`convert`, :func:`unit_factor`): concentration (``%``, ``ppm``, ``g/t``, ``ppb``, ``ppt`` ...),
  precious-metal grade (``oz-tr/ts``, ``dwt/tl`` ...), length, area, volume, mass and density. A factor is
  defined only between units of the same dimension, so ``%`` to ``m`` raises instead of returning a number.
- **Molar** (:func:`compound_factor`): mass of a compound per unit mass of the element it carries, computed from
  standard atomic weights, e.g. ``Al -> Al2O3 = 1.8895`` and ``Al2O3 -> Al = 0.5292``. Any formula made of the
  elements in :data:`ATOMIC_WEIGHTS` works, so the list is not limited to a fixed table.

Conventions:

- ``ppt`` is parts per **trillion** (1 % = 1e10 ppt), as in most assay databases. Parts per thousand is ``permil``.
- ``ppm``, ``g/t``, ``mg/kg`` and ``ug/g`` are the same mass fraction (1e-6).
- ``tl`` = long ton (1016.047 kg), ``ts`` = short ton (907.185 kg), ``oz-tr`` = troy ounce (31.1034768 g),
  ``dwt`` = pennyweight (1/20 troy ounce), ``gr`` = grain (1/480 troy ounce), ``oz`` = avoirdupois ounce (28.3495 g).
- Liquid concentrations (``mg/l``, ``ug/l``) are not converted to mass fractions; that needs a density.

Example::

    >>> round(convert(1.0, "oz-tr/ts", "g/t"), 4)
    34.2857
    >>> round(compound_factor("Fe", "Fe2O3"), 4)
    1.4297
"""

from __future__ import annotations

import re

import numpy as np

# Standard atomic weights (IUPAC 2021, abridged to 5 significant figures where an interval is given).
ATOMIC_WEIGHTS = {
    "H": 1.008, "Li": 6.94, "Be": 9.0122, "B": 10.81, "C": 12.011, "N": 14.007, "O": 15.999, "F": 18.998,
    "Na": 22.990, "Mg": 24.305, "Al": 26.982, "Si": 28.085, "P": 30.974, "S": 32.06, "Cl": 35.45, "K": 39.098,
    "Ca": 40.078, "Sc": 44.956, "Ti": 47.867, "V": 50.942, "Cr": 51.996, "Mn": 54.938, "Fe": 55.845,
    "Co": 58.933, "Ni": 58.693, "Cu": 63.546, "Zn": 65.38, "Ga": 69.723, "Ge": 72.630, "As": 74.922,
    "Se": 78.971, "Br": 79.904, "Rb": 85.468, "Sr": 87.62, "Y": 88.906, "Zr": 91.224, "Nb": 92.906,
    "Mo": 95.95, "Ru": 101.07, "Rh": 102.91, "Pd": 106.42, "Ag": 107.87, "Cd": 112.41, "In": 114.82,
    "Sn": 118.71, "Sb": 121.76, "Te": 127.60, "I": 126.90, "Cs": 132.91, "Ba": 137.33, "La": 138.91,
    "Ce": 140.12, "Pr": 140.91, "Nd": 144.24, "Sm": 150.36, "Eu": 151.96, "Gd": 157.25, "Tb": 158.93,
    "Dy": 162.50, "Ho": 164.93, "Er": 167.26, "Tm": 168.93, "Yb": 173.05, "Lu": 174.97, "Hf": 178.49,
    "Ta": 180.95, "W": 183.84, "Re": 186.21, "Os": 190.23, "Ir": 192.22, "Pt": 195.08, "Au": 196.97,
    "Hg": 200.59, "Tl": 204.38, "Pb": 207.2, "Bi": 208.98, "Th": 232.04, "U": 238.03,
}

_TOKEN = re.compile(r"([A-Z][a-z]?)(\d*)")


def _canonical_formula(formula: str) -> str:
    """Restore element case in an upper-case formula such as ``AL2O3`` or ``BASO4`` (left to right, longest match)."""
    if any(c.islower() for c in formula):
        return formula
    out, i = [], 0
    while i < len(formula):
        two = formula[i:i + 2].capitalize()
        one = formula[i]
        if len(two) == 2 and two.isalpha() and two in ATOMIC_WEIGHTS and not _single_then_valid(formula, i):
            out.append(two)
            i += 2
        elif one.isdigit():
            out.append(one)
            i += 1
        elif one in ATOMIC_WEIGHTS:
            out.append(one)
            i += 1
        else:
            raise ValueError(f"cannot read formula {formula!r}")
    return "".join(out)


def _single_then_valid(formula: str, i: int) -> bool:
    """True where an upper-case pair must be read as two elements instead of one.

    Upper-case codes are ambiguous (``CO`` = cobalt or C + O). Assay-database codes mean the metal, so the
    two-letter element wins, except the carbonate group ``CO3`` after a cation (``CACO3``, ``LI2CO3``, ``MGCO3``).
    """
    return i > 0 and formula[i:i + 3] == "CO3"


def formula_mass(formula: str) -> float:
    """Molar mass (g/mol) of a formula such as ``Fe2O3``, ``BaSO4`` or upper-case ``BASO4``."""
    f = _canonical_formula(formula.strip())
    pos, total = 0, 0.0
    for m in _TOKEN.finditer(f):
        if m.start() != pos:
            raise ValueError(f"cannot read formula {formula!r}")
        el, n = m.group(1), m.group(2)
        if el not in ATOMIC_WEIGHTS:
            raise ValueError(f"unknown element {el!r} in {formula!r}")
        total += ATOMIC_WEIGHTS[el] * (int(n) if n else 1)
        pos = m.end()
    if pos != len(f) or total == 0:
        raise ValueError(f"cannot read formula {formula!r}")
    return total


def element_count(formula: str, element: str) -> int:
    """Number of atoms of ``element`` in ``formula`` (0 if absent)."""
    f = _canonical_formula(formula.strip())
    el = element.strip().capitalize()
    return sum(int(n) if n else 1 for e, n in _TOKEN.findall(f) if e == el)


def compound_factor(source: str, target: str) -> float:
    """Mass factor from ``source`` to ``target`` where one is an element contained in the other.

    ``compound_factor("Al", "Al2O3")`` = 1.8895 (multiply Al % by it to get Al2O3 %) and
    ``compound_factor("Al2O3", "Al")`` = 0.5292. Two compounds sharing one element (``CaF2`` to ``F``,
    ``Fe2O3`` to ``FeO``) work through that element when exactly one is a pure element or the pair shares
    a single metal.

    Raises:
        ValueError: no shared element, or an unreadable formula.
    """
    s, t = _canonical_formula(source.strip()), _canonical_formula(target.strip())
    s_els = {e for e, _ in _TOKEN.findall(s)}
    t_els = {e for e, _ in _TOKEN.findall(t)}
    if len(s_els) == 1 and s_els <= t_els:  # element -> compound
        el = next(iter(s_els))
        el_in_t = element_count(t, el) * ATOMIC_WEIGHTS[el]
        el_in_s = element_count(s, el) * ATOMIC_WEIGHTS[el]
        return formula_mass(t) / el_in_t * el_in_s / formula_mass(s)
    if len(t_els) == 1 and t_els <= s_els:  # compound -> element
        return 1.0 / compound_factor(t, s)
    shared = (s_els & t_els) - {"O", "S", "C", "Cl", "F"}
    if len(shared) == 1:
        el = next(iter(shared))
        return compound_factor(s, el) * compound_factor(el, t)
    raise ValueError(f"no single shared element between {source!r} and {target!r}")


# unit -> (dimension, factor to the base unit of that dimension)
# bases: fraction (mass fraction), m, m2, m3, g, t, kg/m3 (density), g/m3 (in-situ grade), g/t-equivalent via fraction
_TROY_OZ = 31.1034768
_DWT = _TROY_OZ / 20
_GRAIN = _TROY_OZ / 480
_AVDP_OZ = 28.349523125
_LB = 453.59237
_TL = 1016.0469088  # kg
_TS = 907.18474  # kg
_YD = 0.9144
_FT = 0.3048
_IN = 0.0254
_MILE = 1609.344
_ACRE = 4046.8564224

UNITS = {
    # mass fraction
    "fraction": ("fraction", 1.0), "ratio": ("fraction", 1.0),
    "%": ("fraction", 1e-2), "pct": ("fraction", 1e-2),
    "permil": ("fraction", 1e-3),
    "ppm": ("fraction", 1e-6), "g/t": ("fraction", 1e-6), "gpt": ("fraction", 1e-6), "gm/t": ("fraction", 1e-6),
    "mg/kg": ("fraction", 1e-6), "ug/g": ("fraction", 1e-6), "mg/g": ("fraction", 1e-3), "kg/t": ("fraction", 1e-3),
    "ppb": ("fraction", 1e-9), "ug/kg": ("fraction", 1e-9), "mg/t": ("fraction", 1e-9),
    "ppt": ("fraction", 1e-12),
    # precious-metal grade per imperial ton -> mass fraction
    "oz-tr/tl": ("fraction", _TROY_OZ / (_TL * 1e3)), "oz-tr/ts": ("fraction", _TROY_OZ / (_TS * 1e3)),
    "dwt/tl": ("fraction", _DWT / (_TL * 1e3)), "dwt/ts": ("fraction", _DWT / (_TS * 1e3)),
    "lb/tl": ("fraction", _LB / (_TL * 1e3)), "lb/ts": ("fraction", _LB / (_TS * 1e3)),
    # length
    "m": ("length", 1.0), "mm": ("length", 1e-3), "cm": ("length", 1e-2), "dm": ("length", 0.1), "km": ("length", 1e3),
    "inch": ("length", _IN), "foot": ("length", _FT), "ft": ("length", _FT), "yard": ("length", _YD),
    "yd": ("length", _YD), "mile": ("length", _MILE),
    # area
    "m2": ("area", 1.0), "mm2": ("area", 1e-6), "cm2": ("area", 1e-4), "km2": ("area", 1e6), "ha": ("area", 1e4),
    "ac": ("area", _ACRE), "acre": ("area", _ACRE), "foot2": ("area", _FT ** 2), "ft2": ("area", _FT ** 2),
    "yard2": ("area", _YD ** 2), "mile2": ("area", _MILE ** 2),
    # volume
    "m3": ("volume", 1.0), "mm3": ("volume", 1e-9), "cm3": ("volume", 1e-6), "dm3": ("volume", 1e-3),
    "l": ("volume", 1e-3), "ml": ("volume", 1e-6), "kl": ("volume", 1.0),
    "foot3": ("volume", _FT ** 3), "ft3": ("volume", _FT ** 3),
    "yard3": ("volume", _YD ** 3), "yd3": ("volume", _YD ** 3),
    # mass (base g)
    "g": ("mass", 1.0), "mg": ("mass", 1e-3), "ug": ("mass", 1e-6), "kg": ("mass", 1e3), "t": ("mass", 1e6),
    "tl": ("mass", _TL * 1e3), "ts": ("mass", _TS * 1e3), "lb": ("mass", _LB),
    "oz-tr": ("mass", _TROY_OZ), "oz-fn": ("mass", _TROY_OZ), "oz": ("mass", _AVDP_OZ),
    "dwt": ("mass", _DWT), "gr": ("mass", _GRAIN), "carat-m": ("mass", 0.2), "ct": ("mass", 0.2),
    # density (base kg/m3)
    "kg/m3": ("density", 1.0), "t/m3": ("density", 1e3), "g/cm3": ("density", 1e3), "kg/l": ("density", 1e3),
    # in-situ grade per volume (base g/m3)
    "g/m3": ("grade_volume", 1.0), "oz/yd3": ("grade_volume", _AVDP_OZ / _YD ** 3),
    "oz-tr/yd3": ("grade_volume", _TROY_OZ / _YD ** 3), "dwt/yd3": ("grade_volume", _DWT / _YD ** 3),
    "lb/yd3": ("grade_volume", _LB / _YD ** 3),
    # liquid concentration (base mg/l)
    "mg/l": ("liquid", 1.0), "ug/l": ("liquid", 1e-3), "g/l": ("liquid", 1e3),
    # magnetic susceptibility: SI = 4*pi * cgs
    "si": ("susceptibility", 1.0), "mks": ("susceptibility", 1.0), "cgs": ("susceptibility", 4 * np.pi),
}


def _key(unit: str) -> str:
    u = unit.strip().lower().replace("µ", "u")
    if u not in UNITS:
        raise ValueError(f"unknown unit {unit!r}")
    return u


def unit_dimension(unit: str) -> str:
    """Dimension of a unit (``fraction``, ``length``, ``area``, ``volume``, ``mass``, ``density`` ...)."""
    return UNITS[_key(unit)][0]


def unit_factor(source: str, target: str) -> float:
    """Factor ``f`` so that ``value_in_target = value_in_source * f``.

    Raises:
        ValueError: unknown unit, or units of different dimensions (e.g. ``%`` to ``m``).
    """
    ds, fs = UNITS[_key(source)]
    dt, ft = UNITS[_key(target)]
    if ds != dt:
        raise ValueError(f"cannot convert {source!r} ({ds}) to {target!r} ({dt})")
    return fs / ft


def convert(value, source: str, target: str):
    """Convert a scalar or array from ``source`` to ``target`` units (NaN stays NaN)."""
    f = unit_factor(source, target)
    return np.asarray(value, dtype=float) * f if np.ndim(value) else float(value) * f


def check_factor_table(rows, rel_tol: float = 1e-3):
    """Check a conversion table (rows of ``(code_from, code_to, factor, kind)``) against computed factors.

    ``kind`` is ``"MOLAR"`` or ``"UNIT"``. Returns a list of dicts with the expected factor, the relative error
    and a status: ``ok``, ``wrong`` (differs by more than ``rel_tol``), ``inverted`` (equals 1/expected) or
    ``not_checked`` (unit or formula not known here). Codes are read case-insensitively.
    """
    out = []
    for code_from, code_to, factor, kind in rows:
        rec = {"from": code_from, "to": code_to, "factor": float(factor), "kind": kind,
               "expected": np.nan, "rel_err": np.nan, "status": "not_checked"}
        try:
            molar = str(kind).upper() == "MOLAR"
            exp = compound_factor(code_from, code_to) if molar else unit_factor(code_from, code_to)
        except (ValueError, KeyError, ZeroDivisionError):
            out.append(rec)
            continue
        rec["expected"] = exp
        f = float(factor)
        rec["rel_err"] = abs(f - exp) / abs(exp) if exp else np.nan
        if rec["rel_err"] <= rel_tol:
            rec["status"] = "ok"
        elif f and abs(1 / f - exp) / abs(exp) <= rel_tol:
            rec["status"] = "inverted"
        else:
            rec["status"] = "wrong"
        out.append(rec)
    return out
