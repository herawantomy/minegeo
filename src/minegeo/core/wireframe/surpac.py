"""Read Surpac binary string (``.str``) + DTM (``.dtm``) pairs as :class:`~minegeo.core.wireframe.mesh.Mesh`.

Binary layout (big-endian):

- ``.str``: two text lines, 4 bytes, then 29-byte point records (int32, 1-byte string number, Y, X, Z as doubles).
  String separators are zero records and count in the point numbering; the file ends with ``END``.
- ``.dtm``: a text header ending in ``END``, then per trisolation a ``0x02`` header (id and text) and 33-byte
  triangle records (``0x03``, int32 id, int32 p1 p2 p3 = 1-based point numbers, three int32 neighbours, int32);
  ``0xFF`` ends the file.

Text (ASCII) Surpac files are not read here.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from minegeo.core.wireframe.mesh import Mesh


def read_surpac(path: str | Path) -> Mesh:
    """Read a Surpac binary ``.str`` / ``.dtm`` pair (give either file) as one mesh named after the file.

    Raises:
        ValueError: a file of the pair is missing or is not a Surpac binary file.
    """
    p = Path(path)
    str_path, dtm_path = p.with_suffix(".str"), p.with_suffix(".dtm")
    for f in (str_path, dtm_path):
        if not f.exists():
            raise ValueError(f"Surpac wireframe needs both .str and .dtm: {f.name} not found")
    b = str_path.read_bytes()
    try:
        start = b.index(b"\n", b.index(b"\n") + 1) + 1 + 4
        end = b.rindex(b"END")
    except ValueError as exc:
        raise ValueError(f"{str_path.name} is not a Surpac binary string file") from exc
    n = (end - start) // 29
    rec = np.frombuffer(b[start:start + n * 29],
                        dtype=np.dtype([("a", ">i4"), ("s", "u1"), ("y", ">f8"), ("x", ">f8"), ("z", ">f8")]))
    vertices = np.c_[rec["x"], rec["y"], rec["z"]]
    d = dtm_path.read_bytes()
    i = d.find(b"neighbours=")
    if i < 0:
        raise ValueError(f"{dtm_path.name} is not a Surpac binary DTM file")
    i -= 5
    tris = []
    while i < len(d) - 4:
        t = d[i]
        if t == 3:
            tris.append(struct.unpack(">3i", d[i + 5:i + 17]))
            i += 33
        elif t == 2:
            j = d.index(b"\x00", i + 6)
            while j < len(d) and d[j] == 0:
                j += 1
            i = j
        else:
            k = d.find(b"neighbours=", i)
            if t == 0xFF or k < 0:
                break
            i = k - 5
    tri = np.array(tris, dtype=np.int64).reshape(-1, 3) - 1
    tri = tri[((tri >= 0) & (tri < len(vertices))).all(axis=1)]
    used = np.unique(tri)                       # string separators are (0, 0, 0) records: keep used points only
    remap = -np.ones(len(vertices), dtype=np.int64)
    remap[used] = np.arange(used.size)
    return Mesh(vertices[used], remap[tri], name=p.stem)


def load_wireframes(spec: str) -> list[Mesh]:
    """Meshes from a list of files or patterns separated by ``;`` or new lines: Surpac ``.str``/``.dtm`` pairs
    (each pair once) and Micromine ``.tridb`` files (every wireframe inside).

    Raises:
        ValueError: a pattern matches no file, or a file type is not supported.
    """
    from minegeo.core.wireframe.tridb import read_tridb

    meshes: list[Mesh] = []
    seen: set[Path] = set()
    for part in [s.strip().strip('"') for s in str(spec).replace("\n", ";").split(";") if s.strip()]:
        p = Path(part)
        files = sorted(p.parent.glob(p.name)) if any(c in p.name for c in "*?[") else [p]
        files = [f for f in files if f.exists()]
        if not files:
            raise ValueError(f"no wireframe file found for {part!r}")
        for f in files:
            if f.suffix.lower() in (".str", ".dtm"):
                key = f.with_suffix("")
                if key not in seen:
                    seen.add(key)
                    meshes.append(read_surpac(f))
            elif f.suffix.lower() == ".tridb":
                meshes.extend(read_tridb(f).values())
            else:
                raise ValueError(f"{f.name}: wireframes must be Surpac .str/.dtm or Micromine .tridb")
    return meshes


def inside_any(meshes: list[Mesh], points: np.ndarray) -> np.ndarray:
    """True for points inside any of the closed meshes."""
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    out = np.zeros(len(pts), dtype=bool)
    for m in meshes:
        lo, hi = m.bounds
        box = ((pts >= lo) & (pts <= hi)).all(axis=1) & ~out
        if box.any():
            out[box] = m.contains(pts[box])
    return out
