# Reconciliation: definitions, acceptance limits and a worked example

## Stages

A **stage** is one estimate or measurement of the same ore. Each stage is a set of parcels with `period`, `stage`,
`dry_t` and grade columns. MineGeo uses these stages; you can name your own.

| Stage | What it is | Typical source |
|---|---|---|
| `resource_model` | Resource (or reserve) block model inside the mined volume, ore by the period's ore rule | `reconcile_period`, `model_stage` |
| `gc_model` | Grade-control block model inside the same volume, same ore rule | `reconcile_period`, `model_stage` |
| `mined` | What the production model says left the pit or stope (survey depletion × GC model) | `production.mined_summary` |
| `mill` | Plant feed: weighed dry tonnes and head grade (balanced by the metallurgical balance) | `production.mill_stage` |

## Factors

For a factor **actual / reference**, on the same period and grade unit:

- **tonnage factor** = actual dry t / reference dry t
- **grade factor** = actual mass-weighted grade / reference mass-weighted grade
- **metal factor** = actual contained metal / reference contained metal = tonnage factor × grade factor

| Factor | Actual / reference | What it measures |
|---|---|---|
| **F1** | `gc_model` / `resource_model` | How well the resource model predicts the closer-spaced GC model |
| **F2** | `mill` / `gc_model` | Dilution and ore loss in mining, plus sampling and weighing at the plant |
| **F3** | `mill` / `resource_model` | End to end (= F1 × F2 when all stages cover the same ore) |
| **MCF** | `mined` / `gc_model` | Mine call factor: what was dug against what GC planned |

Rules:

- Grades are **mass-weighted**: metal is summed, then divided by tonnes. Grades are never averaged directly.
- A zero or missing denominator gives `NaN` with a `status` such as `unavailable: no data for stage reserve`.
  It never gives infinity or zero.
- A parcel with a missing grade is left out of that grade's metal, and the shortfall appears in `coverage`
  (the share of tonnes with a grade). It is not counted as zero grade.
- `ALL` rows are period totals built from tonnes and metal, not averages of the period factors.
- The **waterfall** splits each step's metal change into a *tonnage effect* = (t₂ − t₁) × g₁ and a *grade
  effect* = t₂ × (g₂ − g₁). The two effects add up exactly to the metal change.

## Default acceptance limits

These are industry rules of thumb, not a standard. Agree the limits for each mine, record them with the
reconciliation, and judge on quarterly and year-to-date totals, not on single weeks.

| Metal factor | Default status | Usual response |
|---|---|---|
| 0.90 – 1.10 | **Acceptable** | Report |
| 0.85 – 0.90 or 1.10 – 1.15 | **Investigate** | Look for the cause: tonnage or grade? one area or everywhere? |
| < 0.85 or > 1.15 | **Action** | Review the model, sampling or mining practice before the next period |

Read the tonnage factor and grade factor together:

- High tonnes with low grade usually means dilution.
- Low tonnes with high grade usually means ore loss or a model that is too smooth.
- A steady bias across periods matters more than one large miss.

## Worked example

Two weeks, three stages, gold in g/t:

```python
import pandas as pd

from minegeo.reconciliation import reconcile, waterfall

parcels = pd.DataFrame({
    "period": ["W1", "W1", "W1", "W2", "W2", "W2"],
    "stage": ["resource_model", "gc_model", "mill"] * 2,
    "dry_t": [10_000, 11_000, 10_500, 9_000, 9_400, 9_300],
    "Au": [2.00, 1.90, 1.85, 2.20, 2.10, 2.00],
})
factors = {"F1": ("gc_model", "resource_model"), "F2": ("mill", "gc_model"), "F3": ("mill", "resource_model")}
res = reconcile(parcels, {"Au": "g/t"}, factors)

w1_f1 = res[(res.period == "W1") & (res.factor == "F1")].iloc[0]
assert round(w1_f1.tonnage_factor, 3) == 1.100      # 11 000 / 10 000
assert round(w1_f1.grade_factor, 3) == 0.950        # 1.90 / 2.00
assert round(w1_f1.metal_factor, 3) == 1.045        # 20 900 g / 20 000 g

total_f3 = res[(res.period == "ALL") & (res.factor == "F3")].iloc[0]
# mill metal 10 500 x 1.85 + 9 300 x 2.00 = 38 025 g; resource 10 000 x 2.00 + 9 000 x 2.20 = 39 800 g
assert round(total_f3.metal_factor, 4) == round(38_025 / 39_800, 4)   # 0.9554 -> acceptable

steps = waterfall(parcels[parcels.period == "W1"], "Au", "g/t", ["resource_model", "gc_model", "mill"])
first = steps.iloc[0]
assert round(first.tonnage_effect) == 2_000          # (11 000 - 10 000) x 2.00
assert round(first.grade_effect) == -1_100           # 11 000 x (1.90 - 2.00)
assert round(first.metal_change) == 900
```

In week 1 the GC model found 10 % more tonnes than the resource model, at 5 % lower grade (F1 metal 1.045).
The mill then received 4.5 % fewer tonnes at a slightly lower grade still. Over both weeks F3 = 0.955, which is
inside the default acceptable range.

For one period of a running mine, `reconcile_period` builds the stages itself from the two block models, the two
survey surfaces, the ore rule and the mill feed. The app's **Reconciliation chain** task wraps it.
