"""App: the local browser app (home tiles per stage A-E, step-by-step forms, demo data, run folders, repeat last
run). Start it with ``minegeo app``; it serves on 127.0.0.1 only and works offline.
"""

from minegeo.app.recipes import RECIPES, STAGES
from minegeo.app.server import App, serve

__all__ = ["App", "RECIPES", "STAGES", "serve"]
