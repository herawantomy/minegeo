"""Assay QA/QC: certified reference materials (CRMs), blanks and duplicates, and a pass / warn / fail per batch.

Input is one assay table with ``sample_id``, ``batch`` (lab batch or certificate), ``sample_type`` and grade columns
(``Au_gpt``, ``Cu_pct`` ...); CRM rows also carry ``standard_id`` and duplicate rows ``parent_id`` (the original
sample). Which ``sample_type`` codes are CRMs, blanks or duplicates is set by the caller.

- **CRM**: z = (result - certified) / certified SD. |z| <= 2 pass, 2 < |z| <= 3 warning, |z| > 3 fail; two results
  of the same CRM in one batch beyond 2 SD on the same side also fail. Bias per CRM = mean result / certified - 1.
- **Blank**: fail when the result is above the limit for that grade.
- **Duplicate**: half absolute relative difference HARD = |a - b| / (a + b) x 100 against a limit per duplicate type;
  pairs whose mean is below ``min_mean`` (near detection) are reported but not judged.
- **Batch**: fail when any CRM or blank fails, warning when a CRM warns, else pass. Duplicates are reported with
  the batch but do not fail it on their own (precision is judged over many pairs).

Missing results are reported, never read as zero.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from minegeo.core.contract import grade_columns

PASS, WARN, FAIL = "pass", "warning", "fail"
CHECK = "check"                # a CRM failed, but fewer than the batch limit: check the batch, not failed
NOT_JUDGED = "not judged"      # cannot be judged (no reference value, no result ...): left out of pass / fail


@dataclass
class QAQCResult:
    crm: pd.DataFrame
    blanks: pd.DataFrame
    duplicates: pd.DataFrame
    batches: pd.DataFrame
    crm_summary: pd.DataFrame
    duplicate_summary: pd.DataFrame


def _codes(v: Iterable[str] | str) -> set[str]:
    return {s.strip().upper() for s in (v.split(",") if isinstance(v, str) else v) if s.strip()}


def check_crm(assays: pd.DataFrame, certificates: pd.DataFrame, codes: Iterable[str] | str,
              grades: list[str], *, pass_pct: float | None = None, fail_pct: float | None = None,
              warn_sd: float = 2.0, fail_sd: float = 3.0) -> pd.DataFrame:
    """One row per CRM result and grade with the certified value, bias, z-score and status.

    ``certificates``: ``standard_id, grade, certified, sd`` (one row per CRM and grade column); with a ``method``
    column (and ``method`` on the assays) the value for the sample's own assay method is used first, then the
    ``preferred`` one, then any.

    Rule: without ``pass_pct`` / ``fail_pct``, by SD only: beyond ``warn_sd`` = warning, beyond ``fail_sd`` = fail,
    and two results of one CRM beyond ``warn_sd`` on the same side in a batch fail. With them (bias % and SD
    together): fail when |bias| > ``fail_pct`` and beyond ``fail_sd``; warning when |bias| > ``pass_pct`` and beyond
    ``warn_sd``; otherwise pass. A CRM without a usable reference value or result is "not judged".
    """
    crm = assays[assays["sample_type"].astype(str).str.upper().isin(_codes(codes))]
    cert = certificates.assign(standard_id=certificates["standard_id"].astype(str))
    by_method = "method" in cert.columns and "method" in assays.columns
    if "preferred" in cert.columns:
        cert = cert.sort_values("preferred", ascending=False, kind="stable")
    rows = []
    for g in grades:
        cg = cert[cert["grade"] == g]
        anym = cg.drop_duplicates("standard_id").set_index("standard_id")
        exact = cg.drop_duplicates(["standard_id", "method"]).set_index(["standard_id", "method"]) if by_method \
            else None
        for _, r in crm.iterrows():
            sid = str(r.get("standard_id", ""))
            rec = {"batch": r["batch"], "sample_id": r["sample_id"], "standard_id": sid, "grade": g,
                   "result": r[g], "certified": np.nan, "sd": np.nan, "bias_pct": np.nan, "z": np.nan}
            key = (sid, r.get("method"))
            if exact is not None and key in exact.index:
                ref = exact.loc[key]
            elif sid in anym.index:
                ref = anym.loc[sid]
            else:
                rec["status"], rec["note"] = NOT_JUDGED, "no certified value for this CRM"
                rows.append(rec)
                continue
            cv, sd = pd.to_numeric(ref["certified"], errors="coerce"), pd.to_numeric(ref["sd"], errors="coerce")
            rec.update(certified=cv, sd=sd)
            if pd.isna(r[g]):
                rec.update(status=NOT_JUDGED, note="no result")
            elif pd.isna(cv) or pd.isna(sd) or float(sd) <= 0 or float(cv) == 0:
                rec.update(status=NOT_JUDGED, note="no certified value or SD")
            else:
                z = (float(r[g]) - float(cv)) / float(sd)
                bias = (float(r[g]) - float(cv)) / float(cv) * 100
                if pass_pct is None or fail_pct is None:
                    status = PASS if abs(z) <= warn_sd else (WARN if abs(z) <= fail_sd else FAIL)
                elif abs(bias) > fail_pct and abs(z) > fail_sd:
                    status = FAIL
                elif abs(bias) > pass_pct and abs(z) > warn_sd:
                    status = WARN
                else:
                    status = PASS
                rec.update(z=z, bias_pct=bias, status=status, note="")
            rows.append(rec)
    out = pd.DataFrame(rows, columns=["batch", "sample_id", "standard_id", "grade", "result", "certified", "sd",
                                      "bias_pct", "z", "status", "note"])
    if pass_pct is not None and fail_pct is not None:
        return out
    # SD rule: two results of the same CRM in one batch beyond warn_sd on the same side
    for _key, grp in out.dropna(subset=["z"]).groupby(["batch", "standard_id", "grade"]):
        for side in (1, -1):
            hits = grp.index[(grp["z"] * side) > warn_sd]
            if len(hits) >= 2:
                out.loc[hits, "status"] = FAIL
                out.loc[hits, "note"] = "two results beyond 2 SD on the same side in this batch"
    return out


def check_blanks(assays: pd.DataFrame, codes: Iterable[str] | str, limits: Mapping[str, float]) -> pd.DataFrame:
    """One row per blank result and grade with the limit and status (``limits``: grade column -> maximum)."""
    blk = assays[assays["sample_type"].astype(str).str.upper().isin(_codes(codes))]
    rows = []
    for g, lim in limits.items():
        if g not in blk.columns:
            continue
        for _, r in blk.iterrows():
            v = r[g]
            status = NOT_JUDGED if pd.isna(v) else (FAIL if float(v) > lim else PASS)
            rows.append({"batch": r["batch"], "sample_id": r["sample_id"], "grade": g, "result": v, "limit": lim,
                         "status": status, "note": "no result" if pd.isna(v) else ""})
    return pd.DataFrame(rows, columns=["batch", "sample_id", "grade", "result", "limit", "status", "note"])


def check_duplicates(assays: pd.DataFrame, limits: Mapping[str, float], grades: list[str],
                     min_mean: Mapping[str, float] | None = None) -> pd.DataFrame:
    """One row per duplicate pair and grade with HARD and status (``limits``: duplicate type -> HARD limit %)."""
    min_mean = dict(min_mean or {})
    types = {k.upper(): v for k, v in limits.items()}
    dup = assays[assays["sample_type"].astype(str).str.upper().isin(types)]
    parents = assays.set_index(assays["sample_id"].astype(str))
    rows = []
    for _, r in dup.iterrows():
        pid = str(r.get("parent_id", ""))
        t = str(r["sample_type"]).upper()
        for g in grades:
            rec = {"batch": r["batch"], "sample_id": r["sample_id"], "parent_id": pid, "type": t, "grade": g,
                   "original": np.nan, "duplicate": r[g], "hard_pct": np.nan, "limit_pct": types[t]}
            if pid not in parents.index:
                rec.update(status=NOT_JUDGED, note="original sample not found")
            else:
                a = parents.loc[pid, g]
                a = a.iloc[0] if isinstance(a, pd.Series) else a
                rec["original"] = a
                if pd.isna(a) or pd.isna(r[g]):
                    rec.update(status=NOT_JUDGED, note="a result is missing")
                elif (float(a) + float(r[g])) / 2 < min_mean.get(g, 0.0):
                    rec.update(status=NOT_JUDGED, note="mean below the precision limit (near detection)")
                else:
                    s = float(a) + float(r[g])
                    h = abs(float(a) - float(r[g])) / s * 100 if s > 0 else 0.0
                    rec.update(hard_pct=h, status=PASS if h <= types[t] else FAIL, note="")
            rows.append(rec)
    return pd.DataFrame(rows, columns=["batch", "sample_id", "parent_id", "type", "grade", "original", "duplicate",
                                       "hard_pct", "limit_pct", "status", "note"])


NO_BATCH = "(no batch)"


def _batch_text(batch: pd.Series) -> pd.Series:
    """Batch numbers as text; a missing batch is "(no batch)" (pandas 3 keeps NaN through astype(str))."""
    return batch.astype(object).where(batch.notna(), NO_BATCH).astype(str)


def run_qaqc(assays: pd.DataFrame, certificates: pd.DataFrame | None = None, *,
             crm_codes: Iterable[str] | str = "CRM,STD", blank_codes: Iterable[str] | str = "BLK,BLANK",
             duplicate_limits: Mapping[str, float] | None = None, blank_limits: Mapping[str, float] | None = None,
             min_mean: Mapping[str, float] | None = None, grades: list[str] | None = None,
             crm_pass_pct: float | None = None, crm_fail_pct: float | None = None, crm_warn_sd: float = 2.0,
             crm_fail_sd: float = 3.0, batch_crm_fails: int = 1, warnings_pass: bool = False) -> QAQCResult:
    """All checks and the batch summary.

    CRM rule: see :func:`check_crm` (``crm_*`` arguments). A batch fails when ``batch_crm_fails`` or more CRM
    results fail or any blank fails; fewer CRM fails make it "check". With ``warnings_pass`` a batch whose CRMs only
    have warnings passes (the warnings stay in the CRM table).

    Raises:
        KeyError: a required column (``sample_id, batch, sample_type``) is missing.
    """
    for col in ("sample_id", "batch", "sample_type"):
        if col not in assays.columns:
            raise KeyError(f"the assay file needs a {col!r} column")
    grades = grades or list(grade_columns(assays.columns))
    dl = duplicate_limits if duplicate_limits is not None else {"FDUP": 20.0, "CDUP": 10.0, "PDUP": 10.0}
    crm = check_crm(assays, certificates, crm_codes, grades, pass_pct=crm_pass_pct, fail_pct=crm_fail_pct,
                    warn_sd=crm_warn_sd, fail_sd=crm_fail_sd) if certificates is not None else \
        pd.DataFrame(columns=["batch", "status", "standard_id", "grade", "z", "result", "certified"])
    blanks = check_blanks(assays, blank_codes, blank_limits or {})
    dups = check_duplicates(assays, dl, grades, min_mean)

    batches = []
    for b in sorted(_batch_text(assays["batch"]).unique()):
        c = crm[_batch_text(crm["batch"]) == b]
        k = blanks[_batch_text(blanks["batch"]) == b]
        d = dups[_batch_text(dups["batch"]) == b]
        n_warn = int((c["status"] == WARN).sum())
        judged = int(c["status"].isin([PASS, WARN, FAIL]).sum() + k["status"].isin([PASS, FAIL]).sum()
                     + d["status"].isin([PASS, FAIL]).sum())
        has_qc = len(c) + len(k) + len(d) > 0
        crm_fails = int((c["status"] == FAIL).sum())
        blank_fails = int((k["status"] == FAIL).sum())
        if b == NO_BATCH or (has_qc and not judged):
            status = NOT_JUDGED                      # samples without a batch, or QC that cannot be judged
        elif blank_fails or crm_fails >= max(1, int(batch_crm_fails)):
            status = FAIL
        elif crm_fails:
            status = CHECK                           # fewer CRM fails than the batch limit: check, not failed
        elif n_warn and not warnings_pass:
            status = WARN
        else:
            status = PASS
        n_samples = int((_batch_text(assays["batch"]) == b).sum())
        batches.append({"batch": b, "samples": n_samples, "crm": len(c), "crm_fail": int((c["status"] == FAIL).sum()),
                        "crm_warning": n_warn, "blanks": len(k), "blank_fail": int((k["status"] == FAIL).sum()),
                        "duplicates": len(d), "duplicate_fail": int((d["status"] == FAIL).sum()),
                        "not_judged": int((c["status"] == NOT_JUDGED).sum() + (k["status"] == NOT_JUDGED).sum()
                                          + (d["status"] == NOT_JUDGED).sum()), "status": status})
    crm_sum = (crm.dropna(subset=["z"]).groupby(["standard_id", "grade"])
               .agg(n=("z", "size"), mean_result=("result", "mean"), certified=("certified", "first"),
                    mean_z=("z", "mean"), fail=("status", lambda s: int((s == FAIL).sum())))
               .reset_index()) if len(crm) else pd.DataFrame()
    if len(crm_sum):
        crm_sum["bias_pct"] = (crm_sum["mean_result"] / crm_sum["certified"] - 1) * 100
    judged = dups[dups["status"].isin([PASS, FAIL])]
    dup_sum = (judged.groupby(["type", "grade"])
               .agg(pairs=("status", "size"), within_limit_pct=("status", lambda s: (s == PASS).mean() * 100),
                    median_hard_pct=("hard_pct", "median"), limit_pct=("limit_pct", "first"))
               .reset_index()) if len(judged) else pd.DataFrame()
    return QAQCResult(crm, blanks, dups, pd.DataFrame(batches), crm_sum, dup_sum)
