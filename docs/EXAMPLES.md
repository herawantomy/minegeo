# Examples for every Stable function

Each block below runs as written (CI executes every block on every push, `tests/test_docs_examples.py`), and
`tests/test_api_examples.py` checks that every **Stable** function named in [API.md](API.md) appears in one of
them. The comment at the top of each block gives the MineGeo version since which the call has worked as shown.
All data is made up in the block.

## Data contract and units (`core.contract`, `core.units`)

```python
# since 0.1
import pandas as pd
from minegeo.core.contract import fields, grade_columns, validate
from minegeo.core.units import check_unit, contained_metal, grade_from_metal, grams_to_troy_oz, metal_unit

collar = pd.DataFrame({"hole_id": ["H1", "H2"], "x": [10000.0, 10050.0], "y": [50000.0, 50000.0],
                       "z": [1000.0, 1001.0], "depth": [60.0, 45.0], "crs": "LOCAL:MINE_GRID"})
issues = validate(collar, "collar")
assert issues.empty

assays = pd.DataFrame({"hole_id": ["H1", "H1", "H9"], "from_m": [0.0, 1.0, 0.0], "to_m": [1.0, 0.5, 1.0],
                       "Au_gpt": [1.2, 0.8, 0.3]})
issues = validate(assays, "interval", collar)
assert {"from_not_below_to", "unknown_hole"} <= set(issues["check"])    # problems come back as rows

assert grade_columns(["hole_id", "Au_gpt", "Cu_pct"]) == {"Au_gpt": "g/t", "Cu_pct": "%"}
assert "hole_id" in [f.name for f in fields("collar")]
assert check_unit("g/t") == "g/t" and metal_unit("%") == "t"
grams = contained_metal(10000, 2.5, "g/t")                              # 10 000 t at 2.5 g/t
assert grams == 25000 and grade_from_metal(grams, 10000, "g/t") == 2.5
assert round(float(grams_to_troy_oz(grams)), 1) == 803.8
```

## Desurvey (`core.drillhole`)

```python
# since 0.1
import pandas as pd
from minegeo.core.drillhole import add_xyz, locate, stations

collar = pd.DataFrame({"hole_id": ["H1"], "x": [10000.0], "y": [50000.0], "z": [1000.0], "depth": [100.0]})
survey = pd.DataFrame({"hole_id": "H1", "depth": [0.0, 50.0, 100.0], "azimuth": [90.0, 92.0, 95.0],
                       "dip": [-60.0, -58.0, -55.0]})
st, issues = stations(collar, survey)                    # station coordinates, minimum curvature
assert issues.empty and len(st) == 3
xyz = locate(st, ["H1"], [25.0])                         # any depth, on the same arcs
assert xyz.shape == (1, 3) and xyz[0, 2] < 1000.0

intervals = pd.DataFrame({"hole_id": ["H1", "H1"], "from_m": [0.0, 1.0], "to_m": [1.0, 2.0]})
with_xyz, issues = add_xyz(intervals, collar, survey, ends=True)
assert {"x", "y", "z", "x_from", "z_to"} <= set(with_xyz.columns)
```

## Compositing and estimation (`blockmodel`)

```python
# since 0.1 (kriging since 0.3)
import numpy as np
import pandas as pd
from minegeo.blockmodel import Variogram, composite, idw, kriging, length_check, make_grid, parse_variogram

iv = pd.DataFrame({"hole_id": "H1", "from_m": [0.0, 1.0, 2.5, 3.0], "to_m": [1.0, 2.5, 3.0, 4.0],
                   "Au_gpt": [1.0, 2.0, 0.7, 0.5]})
comps, issues = composite(iv, 2.0)
check = length_check(iv, comps, "Au_gpt")                # metal before and after compositing
assert abs(check["metal_in"] - check["metal_out"]) < 1e-9

rng = np.random.default_rng(1)
samples = pd.DataFrame({"x": rng.uniform(0, 100, 50), "y": rng.uniform(0, 100, 50), "z": rng.uniform(0, 20, 50),
                        "Au_gpt": rng.lognormal(0, 0.7, 50)})
blocks = make_grid((5.0, 5.0, 5.0), (10.0, 10.0, 10.0), (10, 10, 2))
model = parse_variogram("nugget=0.2; sph 0.8 60/40/15", azimuth=45)
assert isinstance(model, Variogram)
ok = kriging(blocks, samples, model, ["Au_gpt"], search_factor=1.5)
inv = idw(blocks, samples, ["Au_gpt"], radius=40)
assert {"Au_gpt", "kv", "slope", "n_samples"} <= set(ok.columns)
assert ok["Au_gpt"].notna().any() and inv["Au_gpt"].notna().any()
```

## Reconciliation (`reconciliation`)

```python
# since 0.2
import pandas as pd
from minegeo.reconciliation import factor_values, reconcile, summarise_stages, waterfall

parcels = pd.DataFrame({"period": ["2026-01"] * 4, "stage": ["gc_model", "gc_model", "mill", "mill"],
                        "dry_t": [12000.0, 8000.0, 9500.0, 11200.0], "Au_gpt": [2.1, 1.4, 1.95, 1.6]})
summary = summarise_stages(parcels, {"Au_gpt": "g/t"})
factors = reconcile(parcels, {"Au_gpt": "g/t"}, {"F2": ("gc_model", "mill")})
steps = waterfall(parcels, "Au_gpt", "g/t", ["gc_model", "mill"])
one = factor_values(20000, 1.82, 20700, 1.761, "g/t")
assert round(one["tonnage_factor"], 3) == 1.035
assert set(factors["status"]) == {"ok"} and len(steps) == 1 and len(summary) == 4
```

## Assay QAQC (`qaqc`)

```python
# since 0.2
import pandas as pd
from minegeo.qaqc import check_blanks, check_crm, check_duplicates, run_qaqc

assays = pd.DataFrame([
    {"sample_id": "S1", "batch": "B1", "sample_type": "RC", "standard_id": "", "parent_id": "", "Au_gpt": 2.0},
    {"sample_id": "S2", "batch": "B1", "sample_type": "FDUP", "standard_id": "", "parent_id": "S1", "Au_gpt": 2.2},
    {"sample_id": "C1", "batch": "B1", "sample_type": "CRM", "standard_id": "A", "parent_id": "", "Au_gpt": 1.05},
    {"sample_id": "K1", "batch": "B1", "sample_type": "BLK", "standard_id": "", "parent_id": "", "Au_gpt": 0.01},
])
certificates = pd.DataFrame([{"standard_id": "A", "grade": "Au_gpt", "certified": 1.0, "sd": 0.05}])

result = run_qaqc(assays, certificates, blank_limits={"Au_gpt": 0.05})
assert result.batches.set_index("batch").loc["B1", "status"] == "pass"
crm = check_crm(assays, certificates, "CRM", ["Au_gpt"])
blanks = check_blanks(assays, "BLK", {"Au_gpt": 0.05})
dups = check_duplicates(assays, {"FDUP": 30.0}, ["Au_gpt"])
assert crm["status"].iloc[0] == "pass" and blanks["status"].iloc[0] == "pass" and dups["status"].iloc[0] == "pass"
```

## Database import checks and export (`database`)

```python
# since 0.4
import pandas as pd
import yaml
from minegeo.database import (build_profile, check_file, check_table, export_file, export_table, load_mapping,
                              profile_from_catalog, save_profile)

columns = [("tblSample", "SampleID", 1, "varchar", 20, None, None, "NO", None, 0, 0),
           ("tblSample", "HoleID", 2, "varchar", 20, None, None, "NO", None, 0, 0),
           ("tblSample", "SampleType", 3, "varchar", 10, None, None, "YES", None, 0, 0)]
keys = [("tblSample", "SampleID")]
links = [("tblSample", "SampleType", "tblLibType", "Code")]

# A profile is read from the SQL Server catalog with SELECT statements only. In real use, pass a read-only
# connection, e.g. pyodbc.connect("DRIVER={ODBC Driver 17 for SQL Server};SERVER=...;DATABASE=...;"
# "Trusted_Connection=yes", readonly=True). This stand-in answers the same catalog queries from the rows above.
class CatalogCursor:
    def execute(self, sql, params=()):
        assert sql.lstrip().upper().startswith("SELECT")                 # MineGeo only reads
        if "INFORMATION_SCHEMA.COLUMNS" in sql:
            self.rows = columns
        elif "PRIMARY KEY" in sql:
            self.rows = keys
        elif "sys.foreign_keys" in sql:
            self.rows = links
        elif sql.startswith("SELECT COUNT(*)"):
            self.rows = [(2,)]
        else:
            self.rows = [("RC",), ("CORE",)]
        return self

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.rows[0]


class CatalogConnection:
    def cursor(self):
        return CatalogCursor()


profile = build_profile(CatalogConnection(), ["tblSample"], source="example")
assert profile["codes"] == {"tblLibType.Code": ["CORE", "RC"]}
# The same profile can be assembled from catalog rows without any connection:
same = profile_from_catalog(columns, keys, links, {"tblLibType.Code": ["CORE", "RC"]})
assert same["tables"] == profile["tables"]

rows = pd.DataFrame({"SampleID": ["S1", "S2"], "HoleID": ["H1", "H1"], "SampleType": ["RC", "XX"]})
result = check_table(rows, profile, "tblSample")
assert len(result.ready) == 1 and len(result.held) == 1                 # the unknown code is held

mapping = {"table": "tblSample", "columns": {"SampleID": "sample_id", "HoleID": "hole_id", "SampleType": "kind"},
           "values": {"SampleType": {"rc": "RC", "dd": "CORE"}}}
mine = pd.DataFrame({"sample_id": ["S3"], "hole_id": ["H2"], "kind": ["dd"]})
db_rows, chk = export_table(mine, mapping, profile=profile)
assert db_rows["SampleType"].tolist() == ["CORE"] and len(chk.ready) == 1

with open("mapping.yaml", "w", encoding="utf-8") as f:
    yaml.safe_dump(mapping, f)
save_profile(profile, "profile.yaml")
mine.to_csv("samples.csv", index=False)
assert load_mapping("mapping.yaml")["table"] == "tblSample"
out = export_file("samples.csv", "mapping.yaml", "out", profile_path="profile.yaml")
assert out["n_ready"] == 1
rows.to_csv("rows.csv", index=False)
files = check_file("rows.csv", profile, "tblSample", "checked")
assert files["ready"].exists()
```

## Production tables (`production`)

```python
# since 0.5
from minegeo.production import check_table, metallurgical_balance, read_template, write_template

path = write_template("met_balance", "met_balance.xlsx")                # Data sheet + filled Example sheet
example = read_template(path, sheet="Example")
assert example.held.empty
again = check_table(example.ready, "met_balance")
recovery, issues = metallurgical_balance(again.ready, tolerance_pct=5.0)
products = recovery[recovery["stream"] != "balance"]
assert issues.empty and (products["recovery_pct"] > 0).all()
```
