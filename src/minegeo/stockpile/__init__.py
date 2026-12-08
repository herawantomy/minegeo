"""Stockpile (stage D-E): stockpile ledger with running tonnes and mass-weighted grade; reclaims carry the
stockpile's average grade. Blending is not built yet.
"""

from minegeo.stockpile.ledger import run_ledger

__all__ = ["run_ledger"]
