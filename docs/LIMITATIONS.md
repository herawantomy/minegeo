# Intended use, assumptions and limitations

## Intended use

MineGeo is a toolkit for **day-to-day mine geology work**: data checks, compositing, grade-control estimates,
ore/waste decisions, depletion, production records and reconciliation. It helps a qualified geologist do and
document that work. It does not replace the geologist's judgement.

> **Disclaimer.** MineGeo is early-development software (version 0.x), provided "as is" under the MIT licence
> with no warranty. Its results are not a Mineral Resource or Ore Reserve estimate and are not certified for
> public reporting under JORC, NI 43-101, SAMREC, S-K 1300, KCMI or any other code. Any estimate, classification,
> ore/waste decision or reconciliation used for mine planning, financial decisions or public reporting must be
> reviewed and accepted by a **Competent Person / Qualified Person**, and checked against the site's own
> procedures and validated software. Check results against independent methods before relying on them.

## Data

- Results are only as good as the inputs. MineGeo checks structure and consistency, such as columns, units,
  ranges, overlaps, unknown holes and mixed coordinate systems. It cannot know whether an assay, a survey or a
  density value is *true*.
- Coordinates are used as given, in one projected or local grid in metres. MineGeo does **not** reproject. A
  table with more than one CRS is flagged as an error.
- A missing value stays missing. Coverage is reported wherever missing grades or unsampled lengths affect a
  result.

## Compositing and estimation

- **Ordinary kriging** assumes second-order stationarity inside each domain: a constant but unknown local mean and
  one variogram. Domains must be modelled first. MineGeo estimates within the `domain` you supply and does not
  create domains.
- There is **no automatic top-cut, declustering or change-of-support correction**. Treat outliers before
  estimation. Grade-tonnage curves of kriged blocks are smoothed.
- The variogram fit (`fit_spherical`, `directional_model`) is a **starting model**: nugget plus one spherical
  structure, fitted to experimental points weighted by pair count. Always check it against the experimental
  variograms and the geology.
- **Kriging variance and slope of regression** depend on data geometry and the variogram, not on local grade.
  They are useful for ranking confidence, not as error bars on a block grade.
- **IDW** has no measure of confidence and is offered for comparison and simple work only.

## Grade control and ore probability

- **Ore probability** comes from indicator kriging with a confidence term
  (`P = c × P_kriged + (1 − c) × domain proportion`, with `c = 1 − kv / sill`). It is a practical ranking
  of how likely a block is to be ore, not the result of a conditional simulation. Treat it as an
  approximation. For an economic optimisation of risk, use a simulation-based method.
- Metal equivalents depend on the prices, recoveries and payables you enter. Record them with every result.
- Proposed ore polygons honour a minimum mining width on the block grid only. They are **drafts until a
  geologist approves them**, and do not account for blast movement or equipment selectivity beyond that width.

## Depletion and production

- Survey depletion uses the block centre (whole blocks) or sub-block sampling (partial blocks) between two
  surfaces. Accuracy depends on the surface spacing and block size.
- Production tables are checked for completeness and consistency, but the tonnes and grades in them are the
  site's measurements and are used as given.

## Reconciliation

- Factors compare stages only where the stages cover the **same ore in the same volume and period**. A mismatch
  in volume, cut-off or period gives misleading factors. See [reconciliation.md](reconciliation.md).
- Default acceptance limits (0.90–1.10 acceptable, 0.85–1.15 investigate) are rules of thumb. Each mine sets and
  records its own limits.
- The metallurgical balance checks closure (feed = products + tailings) within a tolerance. It does not
  reconcile stockpile moisture, in-circuit inventory or sampling bias.

## Validation evidence

- [VALIDATION.md](VALIDATION.md) lists the independent checks with their methods, tolerances and results:
  desurvey, depletion, compositing, kriging, inverse distance, variograms and reconciliation, each against a
  closed-form solution, a separately written textbook solver, a brute-force loop or numerical integration.
  The synthetic inputs are published in `validation/data`, and CI re-runs every case on every push.
- Minimum-curvature desurvey has also been compared, privately, with the desurveyed coordinates that a
  commercial drillhole database stores. The coordinates differed by less than 0.005 m, the rounding of the
  stored values, on every hole whose collar and survey records were consistent. Holes with inconsistent
  records were excluded. That data cannot be published, so the public evidence is cases A1–A5 of
  VALIDATION.md.
- The synthetic demo mine (`examples/demo_mine`) runs the full chain against a known "true" deposit, so each
  model's bias can be measured. It is synthetic, on a local grid, and represents no real operation.
- Before relying on MineGeo for a new deposit, run a parallel period against the site's existing software and
  compare the results.
