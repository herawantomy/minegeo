"""Wireframes: read triangulated solids and surfaces, check them, and test points against them."""

from minegeo.core.wireframe.mesh import Mesh
from minegeo.core.wireframe.tridb import list_tridb, read_tridb

__all__ = ["Mesh", "list_tridb", "read_tridb"]
