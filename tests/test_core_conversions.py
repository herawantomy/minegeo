"""Unit and element-to-compound conversion factors."""

import math

import numpy as np
import pytest

from minegeo.core.conversions import (
    check_factor_table,
    compound_factor,
    convert,
    formula_mass,
    unit_factor,
)

# (element or compound, target, reference factor) - standard geochemistry tables
MOLAR_REFERENCE = [
    ("Al", "Al2O3", 1.8895), ("Al2O3", "Al", 0.5292), ("Si", "SiO2", 2.1393), ("Fe", "Fe2O3", 1.4297),
    ("Fe", "FeO", 1.2865), ("Fe", "Fe3O4", 1.3820), ("Ca", "CaO", 1.3992), ("Mg", "MgO", 1.6583),
    ("K", "K2O", 1.2046), ("Na", "Na2O", 1.3480), ("Ti", "TiO2", 1.6681), ("P", "P2O5", 2.2914),
    ("Mn", "MnO", 1.2912), ("Cu", "CuO", 1.2518), ("Zn", "ZnO", 1.2448), ("Pb", "PbS", 1.1548),
    ("Zn", "ZnS", 1.4908), ("Ba", "BaSO4", 1.6994), ("As", "As2O3", 1.3203), ("As", "As2O5", 1.5339),
    ("U", "U3O8", 1.1792), ("Ca", "CaCO3", 2.4973), ("Li", "Li2CO3", 5.3233), ("CaF2", "F", 0.4867),
]


@pytest.mark.parametrize("src,dst,ref", MOLAR_REFERENCE)
def test_molar_factors(src, dst, ref):
    assert compound_factor(src, dst) == pytest.approx(ref, rel=5e-4)


def test_upper_case_codes_read_as_metals():
    assert compound_factor("AL", "AL2O3") == pytest.approx(compound_factor("Al", "Al2O3"))
    assert formula_mass("COO") == pytest.approx(formula_mass("CoO"))  # cobalt, not C + O + O
    assert formula_mass("CACO3") == pytest.approx(formula_mass("CaCO3"))  # carbonate after a cation
    assert formula_mass("CS2O") == pytest.approx(formula_mass("Cs2O"))


def test_round_trip_molar():
    assert compound_factor("Ni", "NiO") * compound_factor("NiO", "Ni") == pytest.approx(1.0)


@pytest.mark.parametrize(
    "src,dst,ref",
    [
        ("%", "ppm", 1e4), ("%", "ppb", 1e7), ("%", "ppt", 1e10), ("g/t", "ppm", 1.0), ("ppb", "ppm", 1e-3),
        ("oz-tr/ts", "g/t", 34.2857), ("oz-tr/tl", "g/t", 30.6122), ("dwt/tl", "g/t", 1.5306),
        ("dwt/ts", "g/t", 1.7143), ("oz-tr", "g", 31.1035), ("dwt", "oz-tr", 0.05), ("gr", "oz-tr", 1 / 480),
        ("yard", "m", 0.9144), ("m", "yard", 1.0936), ("foot", "m", 0.3048), ("ac", "m2", 4046.8564),
        ("ha", "km2", 0.01), ("mile2", "km2", 2.58999), ("yard3", "m3", 0.764555), ("t/m3", "g/cm3", 1.0),
        ("tl", "t", 1.01605), ("ts", "t", 0.907185), ("lb/yd3", "g/m3", 593.276), ("cgs", "si", 4 * math.pi),
    ],
)
def test_unit_factors(src, dst, ref):
    assert unit_factor(src, dst) == pytest.approx(ref, rel=1e-4)


def test_convert_array_and_nan():
    out = convert(np.array([1.0, np.nan]), "%", "ppm")
    assert out[0] == 1e4 and np.isnan(out[1])
    assert convert(2.5, "g/t", "ppb") == pytest.approx(2500.0)


def test_dimension_mismatch_and_unknown_unit():
    with pytest.raises(ValueError):
        unit_factor("%", "m")
    with pytest.raises(ValueError):
        unit_factor("furlong", "m")
    with pytest.raises(ValueError):
        compound_factor("Cu", "ZnO")


def test_check_factor_table_flags_errors():
    rows = [
        ("AL", "AL2O3", 1.8895, "MOLAR"),
        ("AS", "AS2O3", 1.5339, "MOLAR"),  # As2O5 value under the As2O3 code
        ("YARD", "M", 0.9414, "UNIT"),  # digits swapped
        ("GR", "OZ-FN", 480, "UNIT"),  # inverted
        ("MG/L", "PPM", 1, "UNIT"),  # needs a density
    ]
    status = [r["status"] for r in check_factor_table(rows)]
    assert status == ["ok", "wrong", "wrong", "inverted", "not_checked"]
