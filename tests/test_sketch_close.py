"""Contours d'esquisse presque fermés : détection des extrémités libres et fermeture automatique ; stats en cache."""
import numpy as np

from atlas_fab.core.cad import SketchModel
from atlas_fab.core.mesh import Mesh


def _spline_gap(gap):
    m = SketchModel()
    t = np.linspace(0, 2 * np.pi, 20, endpoint=False)
    xy = np.c_[30 * np.cos(t), 20 * np.sin(t)]
    xy = np.vstack([xy, xy[:1] + [0, gap]])                    # dernier point presque sur le premier
    ids = [m.add_point(p) for p in xy]
    m.add_ent("spline", False, pts=ids, p1=ids[0], p2=ids[-1])
    return m


def test_spline_nearly_closed_is_detected_and_closed():
    m = _spline_gap(0.07)
    assert len(m.open_ends()) == 2
    assert m.profiles()[0] == []
    merged, added = m.close_open()
    assert (merged, added) == (1, 0)
    assert m.open_ends() == []
    polys, notes = m.profiles()
    assert len(polys) == 1 and not notes


def test_far_ends_get_a_segment():
    m = SketchModel()
    a, b, c, d = (m.add_point(p) for p in ([0, 0], [40, 0], [40, 30], [0, 25]))
    m.add_line(a, b), m.add_line(b, c), m.add_line(c, d)       # côté gauche manquant (25 mm)
    assert sorted(m.open_ends()) == sorted([a, d])
    assert m.close_open() == (0, 1)
    assert len(m.profiles()[0]) == 1


def test_closed_sketch_has_no_open_ends():
    m = SketchModel()
    p = [m.add_point(q) for q in ([0, 0], [10, 0], [10, 10], [0, 10])]
    for i in range(4):
        m.add_line(p[i], p[(i + 1) % 4])
    assert m.open_ends() == [] and m.close_open() == (0, 0)


def test_boundary_count_and_cached_stats():
    import pyvista as pv
    s = pv.Sphere().triangulate().clean()
    mesh = Mesh(np.asarray(s.points), s.faces.reshape(-1, 4)[:, 1:])
    assert mesh.boundary_edge_count() == 0
    opened = Mesh(mesh.vertices, mesh.faces[1:])
    assert opened.boundary_edge_count() == 3
    st = mesh.stats()
    assert st is mesh.stats()                                  # 2e appel : cache
    assert np.isclose(mesh.stats((2, 2, 2))["volume"], 8 * st["volume"])
