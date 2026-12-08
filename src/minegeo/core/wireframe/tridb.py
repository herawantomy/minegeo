"""Read triangulations from a ``.tridb`` wireframe database (SQLite).

The file is opened read-only and immutable, so nothing (not even a journal file) is written next to it.

Layout found by inspecting files (clean-room; no vendor code or documentation used). Table ``GeneralInformation``
holds one row per triangulation (``ID``, ``Name``, extents, stored ``Volume``); table ``Geometry`` holds one blob per
``ID``. A blob is little-endian:

- header: ``int32 -1``, ``int32 version``, ``int32 n`` (length of the GUID text), ``int32 0``, ``int32``, ``int32``,
  then ``n`` bytes of GUID text;
- then sections, each ``int64 byte_size``, ``int64 section_id``, data: 1 = x, 2 = y, 3 = z (``float64`` arrays),
  4 = triangles (``int32`` vertex index triples, 0-based).

Unknown section ids are skipped. A blob that does not follow this layout raises ``ValueError``.
"""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

import numpy as np

from minegeo.core.wireframe.mesh import Mesh


def _parse(blob: bytes, name: str) -> Mesh:
    if len(blob) < 24 or struct.unpack_from("<i", blob, 0)[0] != -1:
        raise ValueError(f"triangulation {name!r}: unknown geometry layout")
    off = 24 + struct.unpack_from("<i", blob, 8)[0]
    sec = {}
    while off + 16 <= len(blob):
        size, sid = struct.unpack_from("<qq", blob, off)
        off += 16
        if size < 0 or off + size > len(blob):
            raise ValueError(f"triangulation {name!r}: section {sid} runs past the end of the blob")
        sec[sid] = blob[off:off + size]
        off += size
    if not all(k in sec for k in (1, 2, 3, 4)):
        raise ValueError(f"triangulation {name!r}: missing coordinate or triangle section")
    x, y, z = (np.frombuffer(sec[k], "<f8") for k in (1, 2, 3))
    if not (len(x) == len(y) == len(z)):
        raise ValueError(f"triangulation {name!r}: x, y, z have different lengths")
    tri = np.frombuffer(sec[4], "<i4").reshape(-1, 3)
    return Mesh(np.column_stack([x, y, z]), tri, name)


def list_tridb(path: str | Path) -> list[dict]:
    """Names, ids, stored volumes and extents of the triangulations in a ``.tridb`` file."""
    with _open(path) as con:
        rows = con.execute("SELECT ID, Name, Volume, XMinimum, XMaximum, YMinimum, YMaximum, ZMinimum, ZMaximum "
                           "FROM GeneralInformation ORDER BY ID").fetchall()
    keys = ("id", "name", "stored_volume", "xmin", "xmax", "ymin", "ymax", "zmin", "zmax")
    return [dict(zip(keys, r)) for r in rows]


def read_tridb(path: str | Path, names: list[str] | None = None) -> dict[str, Mesh]:
    """Read triangulations from a ``.tridb`` file.

    Args:
        path: the ``.tridb`` file (opened read-only).
        names: triangulation names to read; ``None`` reads all. Empty triangulations are skipped.

    Returns:
        ``{name: Mesh}``.

    Raises:
        KeyError: a requested name is not in the file.
        ValueError: a geometry blob does not follow the known layout.
    """
    with _open(path) as con:
        rows = con.execute("SELECT g.ID, g.Name, m.Geometry FROM GeneralInformation g "
                           "JOIN Geometry m ON m.ID = g.ID ORDER BY g.ID").fetchall()
    found = {name: blob for _, name, blob in rows}
    if names is not None:
        missing = [n for n in names if n not in found]
        if missing:
            raise KeyError(f"not in {Path(path).name}: {missing}")
        found = {n: found[n] for n in names}
    out = {}
    for name, blob in found.items():
        mesh = _parse(blob, name)
        if len(mesh.triangles):
            out[name] = mesh
    return out


def write_tridb_blob(mesh: Mesh, guid: str = "00000000-0000-0000-0000-000000000000") -> bytes:
    """Encode a mesh in the geometry-blob layout (used by the tests to round-trip the reader)."""
    g = guid.encode("ascii")
    head = struct.pack("<iiiiii", -1, 5 << 16, len(g), 0, 9, 0) + g
    body = b""
    for sid, arr in ((1, mesh.vertices[:, 0].astype("<f8")), (2, mesh.vertices[:, 1].astype("<f8")),
                     (3, mesh.vertices[:, 2].astype("<f8")), (4, mesh.triangles.astype("<i4"))):
        data = arr.tobytes()
        body += struct.pack("<qq", len(data), sid) + data
    return head + body


class _open:
    def __init__(self, path):
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(p)
        text = p.absolute().as_posix().replace("%", "%25").replace("?", "%3f").replace("#", "%23")
        if text.startswith("//"):                       # UNC share: file:////host/share/...
            text = "//" + text
        self.con = sqlite3.connect(f"file:{text}?mode=ro&immutable=1", uri=True)

    def __enter__(self):
        return self.con

    def __exit__(self, *exc):
        self.con.close()
