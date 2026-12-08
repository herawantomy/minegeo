"""Survey (stage D): read survey surfaces (XYZ, ESRI ASCII grid, DXF, GeoTIFF with rasterio) and deplete blocks
between two surveys - open-pit surfaces (block-centre test or partial blocks) and underground drive centrelines.
"""

from minegeo.survey.depletion import deplete_between_surfaces, deplete_drive, deplete_fraction, surface_function
from minegeo.survey.surfaces import read_dxf_points, read_esri_ascii, read_surface, to_grid

__all__ = ["deplete_between_surfaces", "deplete_drive", "deplete_fraction", "read_dxf_points", "read_esri_ascii",
           "read_surface", "surface_function", "to_grid"]
