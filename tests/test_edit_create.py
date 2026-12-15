"""Outil Édition : créer une face, pont entre deux bords, ajouter un sommet."""
import numpy as np
import pytest
import pyvista as pv

from atlas_fab.core import editmesh as em
from atlas_fab.core.mesh import Mesh


def _cube():
    c = pv.Cube().triangulate().clean()
    return Mesh(np.asarray(c.points, float), c.faces.reshape(-1, 4)[:, 1:])


def test_make_face_closes_hole_consistently():
    m = _cube()
    top = np.isclose(m.vertices[m.faces].mean(1)[:, 2], 0.5)
    opened = em.delete_faces(m, top)
    assert opened.boundary_edge_count() > 0
    vm = np.isclose(opened.vertices[:, 2], 0.5)
    out, new = em.make_face(opened, vm)
    assert out.boundary_edge_count() == 0
    t = out.to_trimesh()
    assert t.is_watertight and t.is_winding_consistent and t.volume == pytest.approx(1.0, rel=1e-6)


def test_make_face_needs_three():
    m = _cube()
    with pytest.raises(ValueError):
        em.make_face(m, np.isin(np.arange(m.n_vertices), [0, 1]))


def test_bridge_two_rings_makes_closed_tube():
    th = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    ring = lambda z, r: np.c_[r * np.cos(th), r * np.sin(th), np.full(24, z)]  # noqa: E731
    # deux disques face à face (normales vers l'extérieur du futur tube)
    V = np.vstack([ring(0, 10), ring(20, 10), [[0, 0, 0]], [[0, 0, 20]]])
    i = np.arange(24)
    bottom = np.c_[np.roll(i, -1), i, np.full(24, 48)]
    top = np.c_[24 + i, 24 + np.roll(i, -1), np.full(24, 49)]
    m = Mesh(V, np.vstack([bottom, top]))
    edges = np.r_[np.c_[i, np.roll(i, -1)], np.c_[24 + i, 24 + np.roll(i, -1)]]
    out, new = em.bridge(m, "edge", np.sort(edges, axis=1))
    t = out.to_trimesh()
    assert len(new) == 48 and t.is_watertight and t.is_winding_consistent and t.volume > 0


def test_bridge_refuses_single_chain():
    m = _cube()
    with pytest.raises(ValueError):
        em.bridge(m, "edge", np.array([[0, 1]]))


def test_add_vertex_in_face_and_on_edge():
    m = _cube()
    f = 0
    c = m.vertices[m.faces[f]].mean(0)
    out, k = em.add_vertex(m, f, c)
    assert out.n_faces == m.n_faces + 2 and np.allclose(out.vertices[k], c)
    assert out.to_trimesh().is_watertight
    a, b = m.faces[f][:2]
    mid = (m.vertices[a] + m.vertices[b]) / 2
    out2, k2 = em.add_vertex(m, f, mid)
    assert out2.n_faces == m.n_faces + 2 and out2.to_trimesh().is_watertight    # arête coupée des deux côtés


def test_contour_of_open_mesh_and_simplify_keeps_closed():
    from atlas_fab.core.sketch import preset_plane, projection_on_plane, section_on_plane
    from atlas_fab.ops.mesh_ops import simplify
    s = pv.Sphere(radius=20, theta_resolution=120, phi_resolution=120).triangulate().clean()
    m = Mesh(np.asarray(s.points, float), s.faces.reshape(-1, 4)[:, 1:])
    opened = Mesh(m.vertices, m.faces[m.vertices[m.faces].mean(1)[:, 2] < 19.8])   # petit trou au sommet (scan)
    assert opened.boundary_edge_count() > 0
    pl = preset_plane("XZ (face)", 0.0)
    sec, sil = section_on_plane(opened, pl), projection_on_plane(opened, pl)
    assert sec and sil                                   # avant : aucun contour sur une pièce ouverte
    pl2 = preset_plane("XY (dessus)", 0.0)
    q = max(section_on_plane(opened, pl2), key=len)
    assert np.allclose(np.linalg.norm(q, axis=1).mean(), 20, atol=0.2)
    r = simplify(m, max_mb=0.3)
    assert r.n_faces < m.n_faces and r.boundary_edge_count() == 0
