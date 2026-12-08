"""Grade control (stage B-C): cut-off classes (any grade above its cut-off, or one metal equivalent), metal
equivalents from prices x recoveries x payables, tonnes / grade / metal per class, and ore probability (indicator
kriging with a distance-confidence term) giving ore / uncertain / waste for a required probability.
"""

from minegeo.gradecontrol.classes import (
    DEFAULT_MINERALISED,
    DEFAULT_ORE,
    class_summary,
    classify,
    equivalent_factors,
    metal_equivalent,
    net_value_per_unit,
)
from minegeo.gradecontrol.probability import classify_probability, indicator_variogram, ore_probability, slider_data

__all__ = [
    "DEFAULT_MINERALISED",
    "DEFAULT_ORE",
    "class_summary",
    "classify",
    "classify_probability",
    "equivalent_factors",
    "indicator_variogram",
    "metal_equivalent",
    "net_value_per_unit",
    "ore_probability",
    "slider_data",
]
