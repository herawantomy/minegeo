# MineGeo data contract

One contract is shared by every MineGeo module (and by import/export profiles), so a file prepared for one step
works in the next. Conventions:

- Lengths and coordinates in metres; the coordinate reference system is declared per collar (``crs``), never
  assumed.
- ``dip`` is negative downwards (-90 = vertical down); ``azimuth`` is degrees clockwise from grid north, 0-360.
- Grade columns are named ``<element>_<unit>`` (``Au_gpt``, ``Cu_pct``, ``Ag_ppm``, ``Au_ppb``), so the unit travels
  with the column. A missing grade is never zero.
- Intervals are ``from_m`` < ``to_m`` along the hole, measured from the collar.

## collar

| Column | Type | Required | Unit | Range | Description |
|---|---|---|---|---|---|
| `hole_id` | text | yes |  |  | Hole name, unique |
| `x` | float | yes | m |  | Easting |
| `y` | float | yes | m |  | Northing |
| `z` | float | yes | m |  | Collar elevation |
| `depth` | float | yes | m | 0.. | End-of-hole depth |
| `crs` | text | yes |  |  | Coordinate reference system, e.g. EPSG:32633 |
| `azimuth` | float | no | deg | 0..360 | Collar azimuth, used when the hole has no survey |
| `dip` | float | no | deg | -90..90 | Collar dip (negative down), used when the hole has no survey |
| `hole_type` | text | no |  |  | RC, DD, GC ... |
| `dataset` | text | no |  |  | Project or dataset |

## survey

| Column | Type | Required | Unit | Range | Description |
|---|---|---|---|---|---|
| `hole_id` | text | yes |  |  | Hole name, must be in the collar table |
| `depth` | float | yes | m | 0.. | Depth of the reading |
| `azimuth` | float | yes | deg | 0..360 | Azimuth, degrees from grid north |
| `dip` | float | yes | deg | -90..90 | Dip, negative down |

## interval

| Column | Type | Required | Unit | Range | Description |
|---|---|---|---|---|---|
| `hole_id` | text | yes |  |  | Hole name, must be in the collar table |
| `from_m` | float | yes | m | 0.. | Interval start |
| `to_m` | float | yes | m | 0.. | Interval end |
| `sample_id` | text | no |  |  | Sample number |
| `domain` | text | no |  |  | Domain or lithology code; composites break where it changes |
| `<El>_<unit>` | float | no | g/t, ppm, ppb, % | >= 0 | Grade columns, e.g. `Au_gpt`, `Cu_pct` |

## block

| Column | Type | Required | Unit | Range | Description |
|---|---|---|---|---|---|
| `x` | float | yes | m |  | Block centre easting |
| `y` | float | yes | m |  | Block centre northing |
| `z` | float | yes | m |  | Block centre elevation |
| `dx` | float | yes | m | 0.. | Block size east |
| `dy` | float | yes | m | 0.. | Block size north |
| `dz` | float | yes | m | 0.. | Block size vertical |
| `density` | float | no | t/m3 | 0.5..8 | Dry bulk density |
| `domain` | text | no |  |  | Domain code |
| `class` | text | no |  |  | Resource class or ore class |
| `<El>_<unit>` | float | no | g/t, ppm, ppb, % | >= 0 | Grade columns, e.g. `Au_gpt`, `Cu_pct` |

## polygon

| Column | Type | Required | Unit | Range | Description |
|---|---|---|---|---|---|
| `polygon_id` | text | yes |  |  | Polygon name, e.g. ORE-01 |
| `bench` | text | no |  |  | Bench or level |
| `material_class` | text | no |  |  | Ore class or waste |
| `wkt` | text | yes |  |  | Polygon outline as WKT, in the declared CRS |
| `crs` | text | yes |  |  | Coordinate reference system |
| `status` | text | no |  |  | draft or approved |
| `approved_by` | text | no |  |  | Who approved the polygon |
