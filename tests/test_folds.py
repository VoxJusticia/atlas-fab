"""Plis (triangles froissés / retournés, en noir dans la vue) : détection, suppression, et pinceau Lisser."""
import numpy as np
import pyvista as pv

from atlas_fab.core import diagnostics as D
from atlas_fab.core.mesh import Mesh
from atlas_fab.core.sculpt import SculptStroke


def _crumpled():
    s = pv.Sphere(radius=40, theta_resolution=120, phi_resolution=90).triangulate().clean()
    V = np.asarray(s.points, float)
    F = s.faces.reshape(-1, 4)[:, 1:]
    band = (np.abs(V[:, 2] - 5) < 2.5) & (V[:, 0] > 0)
    V2 = V.copy()
    V2[band] += np.random.default_rng(3).normal(scale=1.6, size=(band.sum(), 3))
    return Mesh(V, F), Mesh(V2, F)


def test_remove_folds_closes_and_keeps_shape():
    clean, crumpled = _crumpled()
    assert D.folded_faces(clean).sum() == 0
    assert D.folded_faces(crumpled).sum() > 100
    out, log = D.remove_folds(crumpled)
    assert D.folded_faces(out).sum() == 0
    tm = out.to_trimesh()
    assert tm.is_watertight
    assert abs(tm.volume / clean.to_trimesh().volume - 1) < 0.01
    assert log


def test_remove_folds_limited_to_selection():
    _, crumpled = _crumpled()
    none = np.zeros(crumpled.n_faces, bool)
    out, log = D.remove_folds(crumpled, none)
    assert out.n_faces == crumpled.n_faces and not log


def test_smooth_brush_unfolds():
    _, crumpled = _crumpled()
    st = SculptStroke(crumpled.vertices, crumpled.faces)
    before = int(D.folded_faces(crumpled).sum())
    for k in range(300):
        a = -1.6 + k * 0.0107
        st.dab(np.array([40 * np.cos(a), 40 * np.sin(a), 5.0]), 5.0, 1.0, "Lisser")
    assert D.folded_faces(Mesh(st.v, crumpled.faces)).sum() < before / 3
