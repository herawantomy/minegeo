"""Core: units, the shared data contract and geometry used by every other module (stage A-E foundation).

Implemented: :mod:`minegeo.core.units` (grade units, contained metal), :mod:`minegeo.core.conversions`
(unit conversions, element-to-oxide/sulphide/carbonate factors from atomic weights, checking a database factor
table), :mod:`minegeo.core.contract` (column names, types and units of collar, survey, interval, block and
polygon tables, and their checks),
:mod:`minegeo.core.drillhole` (minimum-curvature desurvey) and :mod:`minegeo.core.wireframe` (triangulated solids
and surfaces: read, check, point-in-solid, surface elevation).
"""
