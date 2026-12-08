"""Digmap (stage C): ore polygons proposed from grade-control blocks with a minimum mining width, outlines as WKT
(drawn and edited in QGIS), tonnes / grade / metal per polygon split by block class (ore maps and blast tonnes),
and approval with name, date and comment. Drawing itself stays in QGIS.
"""

from minegeo.digmap.polygons import approve, inside, parse_wkt, polygon_tonnes, propose_polygons, rings_to_wkt

__all__ = ["approve", "inside", "parse_wkt", "polygon_tonnes", "propose_polygons", "rings_to_wkt"]
