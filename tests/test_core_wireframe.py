import sqlite3

import numpy as np
import pytest

from minegeo.core.wireframe import Mesh, list_tridb, read_tridb
from minegeo.core.wireframe.tridb import write_tridb_blob


def cube(size=10.0, origin=(0.0, 0.0, 0.0)):
    o = np.asarray(origin, float)
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]],
                 float) * size + o
    t = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
         [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]
    return Mesh(v, t, "cube")


def test_cube_closed_and_volume():
    c = cube(10).check()
    assert c["closed"] and c["open_edges"] == 0 and c["volume"] == pytest.approx(1000.0)


def test_open_mesh_reported():
    m = cube()
    m = Mesh(m.vertices, m.triangles[:-1], "open")
    assert not m.check()["closed"] and m.check()["open_edges"] == 3


def test_contains_cube_including_vertex_aligned_points():
    m = cube(10)
    pts = np.array([[5, 5, 5], [0.5, 0.5, 9.5], [11, 5, 5], [5, 5, -1], [5, 5, 10.5],
                    [5, 5, 5.0], [10 / 3, 10 / 3, 2]])          # last two lie on diagonal edges in plan
    assert m.contains(pts).tolist() == [True, True, False, False, False, True, True]


def test_contains_grid_volume_matches():
    m = cube(10, origin=(100.3, 200.7, 50.1))
    g = np.stack(np.meshgrid(*(np.arange(95.0, 120.0, 0.5),) * 2, np.arange(45.0, 70.0, 0.5),
                             indexing="ij"), -1).reshape(-1, 3)
    g[:, 1] += 100
    inside = m.contains(g)
    assert inside.sum() * 0.5 ** 3 == pytest.approx(1000.0, rel=0.03)


def test_surface_z():
    v = np.array([[0, 0, 10], [10, 0, 20], [10, 10, 20], [0, 10, 10]], float)
    s = Mesh(v, [[0, 1, 2], [0, 2, 3]], "topo")
    z = s.surface_z(np.array([[5, 5], [2.5, 7.5], [20, 20]]))
    assert z[0] == pytest.approx(15.0) and z[1] == pytest.approx(12.5) and np.isnan(z[2])


def test_tridb_round_trip(tmp_path):
    p = tmp_path / "solids.tridb"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE GeneralInformation (ID INTEGER, Name TEXT, Volume REAL, XMinimum REAL, XMaximum REAL,"
                " YMinimum REAL, YMaximum REAL, ZMinimum REAL, ZMaximum REAL)")
    con.execute("CREATE TABLE Geometry (ID INTEGER, Geometry BLOB)")
    m = cube(10, origin=(1000, 2000, 300))
    con.execute("INSERT INTO GeneralInformation VALUES (1, 'A', 1000, 1000, 1010, 2000, 2010, 300, 310)")
    con.execute("INSERT INTO Geometry VALUES (1, ?)", (write_tridb_blob(m),))
    con.execute("INSERT INTO GeneralInformation VALUES (2, 'empty', NULL, 0, 0, 0, 0, 0, 0)")
    con.execute("INSERT INTO Geometry VALUES (2, ?)", (write_tridb_blob(Mesh(np.zeros((0, 3)), np.zeros((0, 3)))),))
    con.commit()
    con.close()
    meshes = read_tridb(p)
    assert list(meshes) == ["A"]
    np.testing.assert_array_equal(meshes["A"].vertices, m.vertices)
    assert meshes["A"].check()["volume"] == pytest.approx(list_tridb(p)[0]["stored_volume"])
    with pytest.raises(KeyError):
        read_tridb(p, ["nope"])


def test_bad_blob_rejected(tmp_path):
    from minegeo.core.wireframe.tridb import _parse
    with pytest.raises(ValueError):
        _parse(b"\x00" * 30, "x")
