# Demo mine - MineGeo chain check

Synthetic data only (fixed seed). Resource drilling 25 m, GC drilling 5 m, same true grade.

## Checks

| Step | Result |
|---|---|
| validate resource collar | 81 rows, 0 errors, 0 notes |
| validate resource survey | 486 rows, 0 errors, 0 notes |
| validate resource interval | 13770 rows, 0 errors, 0 notes |
| validate gc collar | 315 rows, 0 errors, 0 notes |
| validate gc survey | 630 rows, 0 errors, 0 notes |
| validate gc interval | 6930 rows, 0 errors, 0 notes |
| composite resource (2 m, by domain) | 13770 samples -> 6867 composites, 40 low-coverage notes |
| composite gc (2 m, by domain) | 6930 samples -> 3444 composites, 2 low-coverage notes |
| block model resource | 51200 blocks, 46652 estimated, 0 contract errors |
| block model gc | 1760 blocks, 1760 estimated, 0 contract errors |
| ore polygons from GC model | 23 polygons over 4 benches, 0 contract errors |
| template check movements | 126 rows, 126 ready, 0 held, issues none |
| template check stockpile | 59 rows, 59 ready, 0 held, issues {'info': 4} |
| template check mill_feed | 83 rows, 83 ready, 0 held, issues {'info': 56} |
| template check met_balance | 12 rows, 12 ready, 0 held, issues none |
| stockpile ledger SP-LG | 59 movements, end balance 1,314 t at 1.62 g/t Au, 1 warnings |
| metallurgical balance | Au recovery 90.0-90.0 %, 0 balance warnings |

## Open pit by week (ore = Au >= 1 g/t)

| Week | Bench | Mined t | Resource ore t | Res Au g/t | GC ore t | GC Au g/t | True ore t | True Au g/t |
|---|---|---|---|---|---|---|---|---|
| 1 | RL995 | 91,500 | 10,800 | 3.59 | 14,450 | 2.11 | 13,388 | 2.32 |
| 2 | RL990 | 91,500 | 10,775 | 3.67 | 13,450 | 2.34 | 12,738 | 2.47 |
| 3 | RL985 | 91,250 | 4,712 | 4.66 | 7,988 | 2.87 | 11,238 | 2.87 |
| 4 | RL980 | 91,500 | 10,775 | 3.72 | 14,438 | 2.92 | 13,412 | 3.13 |

## Underground ore drive (900 RL) by week

| Week | Face chainage m | Development t (blocks) | Design t | Ore t | Ore Au g/t | Waste t |
|---|---|---|---|---|---|---|
| 1 | 25 | 1,662 | 1,688 | 1,012 | 4.05 | 650 |
| 2 | 50 | 1,688 | 1,688 | 1,688 | 4.52 | 0 |
| 3 | 75 | 1,688 | 1,688 | 1,688 | 2.51 | 0 |
| 4 | 100 | 1,688 | 1,688 | 1,012 | 1.48 | 675 |

## Reconciliation factors (Au, open pit)

| Week | Factor | Tonnage | Grade | Metal |
|---|---|---|---|---|
| W1 | F1 | 1.338 | 0.588 | 0.787 |
| W1 | F2 | 0.803 | 0.948 | 0.762 |
| W1 | F3 | 1.075 | 0.557 | 0.599 |
| W1 | MCF | 1.034 | 0.954 | 0.986 |
| W1 | GC_vs_true | 1.079 | 0.909 | 0.981 |
| W1 | RES_vs_true | 0.807 | 1.546 | 1.248 |
| W2 | F1 | 1.248 | 0.639 | 0.797 |
| W2 | F2 | 1.158 | 0.898 | 1.040 |
| W2 | F3 | 1.445 | 0.574 | 0.829 |
| W2 | MCF | 1.024 | 0.947 | 0.970 |
| W2 | GC_vs_true | 1.056 | 0.948 | 1.001 |
| W2 | RES_vs_true | 0.846 | 1.485 | 1.256 |
| W3 | F1 | 1.695 | 0.616 | 1.044 |
| W3 | F2 | 1.127 | 0.901 | 1.015 |
| W3 | F3 | 1.910 | 0.555 | 1.060 |
| W3 | MCF | 1.025 | 0.952 | 0.976 |
| W3 | GC_vs_true | 0.711 | 1.001 | 0.712 |
| W3 | RES_vs_true | 0.419 | 1.626 | 0.682 |
| W4 | F1 | 1.340 | 0.783 | 1.049 |
| W4 | F2 | 0.991 | 0.927 | 0.919 |
| W4 | F3 | 1.328 | 0.726 | 0.964 |
| W4 | MCF | 1.035 | 0.949 | 0.982 |
| W4 | GC_vs_true | 1.076 | 0.932 | 1.003 |
| W4 | RES_vs_true | 0.803 | 1.190 | 0.956 |
| ALL | F1 | 1.358 | 0.666 | 0.905 |
| ALL | F2 | 1.003 | 0.926 | 0.929 |
| ALL | F3 | 1.362 | 0.617 | 0.840 |
| ALL | MCF | 1.030 | 0.950 | 0.979 |
| ALL | GC_vs_true | 0.991 | 0.937 | 0.929 |
| ALL | RES_vs_true | 0.730 | 1.407 | 1.027 |

## Files

data/: drilling (resource 25 m, GC 5 m), block models, ore polygons, weekly open-pit surfaces (op_survey_week0-4) and drive face surveys (ug_survey_week0-4), filled production templates.
results/: composites, stockpile ledger, recoveries, reconciliation stages and factors, UG development.
