"""Wireframes: read triangulated solids and surfaces (Micromine .tridb, Surpac binary .str/.dtm), check them, and
test points against them."""

from minegeo.core.wireframe.mesh import Mesh
from minegeo.core.wireframe.surpac import inside_any, load_wireframes, read_surpac
from minegeo.core.wireframe.tridb import list_tridb, read_tridb

__all__ = ["Mesh", "inside_any", "list_tridb", "load_wireframes", "read_surpac", "read_tridb"]
