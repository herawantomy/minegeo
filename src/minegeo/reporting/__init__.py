"""Reporting (stage E): the report pack - one Excel workbook with a summary sheet, every result table and charts
(reconciliation factors, tonnes per class, stockpile balance, recoveries) and a sign-off line.
"""

from minegeo.reporting.pack import kind_of, report_pack

__all__ = ["kind_of", "report_pack"]
