"""QAQC (stage A): certified reference materials (z-scores, 2 SD / 3 SD rules, bias), blanks (limit per grade),
duplicates (HARD against a limit per duplicate type, near-detection pairs not judged) and pass / warning / fail per
batch.
"""

from minegeo.qaqc.checks import QAQCResult, check_blanks, check_crm, check_duplicates, run_qaqc

__all__ = ["QAQCResult", "check_blanks", "check_crm", "check_duplicates", "run_qaqc"]
