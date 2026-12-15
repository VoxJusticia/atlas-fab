"""« Choisir zone » par tracés géodésiques (méthode de Silicast) : bande entre deux courbes, courbe seule."""
import numpy as np
import pyvista as pv

from atlas_fab.core import zones as Z
from atlas_fab.core.mesh import Mesh


def _tube():
    c = pv.Cylinder(radius=30, height=150, resolution=48, capping=True).triangulate() \
        .subdivide_adaptive(max_edge_len=6)
    return Mesh(np.asarray(c.points, float), c.faces.reshape(-1, 4)[:, 1:])


def _ring(x0, wave=3.0, r=30.0, n=12, lift=0.0):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.stack([x0 + wave * np.sin(2 * t), (r + lift) * np.cos(t), (r + lift) * np.sin(t)], 1)


def test_band_between_two_curves():
    m = _tube()
    flab, vlab, barrier, edges, n = Z.zones(m, [(_ring(-30), True), (_ring(40, lift=1.5), True)])
    assert n == 3 and len(edges)
    c = m.vertices[m.faces].mean(axis=1)
    mid = int(np.argmin(np.linalg.norm(c - [5, 0, 30], axis=1)))
    band = Z.selection_mask(m.faces, vlab, barrier, {int(flab[mid])})
    x = c[band, 0]
    assert x.min() > -35 and x.max() < 45 and x.min() < -25 and x.max() > 35
    assert band.sum() > 0.3 * len(m.faces) and not band[np.abs(c[:, 0]) > 74].any()


def test_single_ring_two_zones_and_open_curve_none():
    m = _tube()
    *_, n = Z.zones(m, [(_ring(10), True)])
    assert n == 2
    half = _ring(10)[:5]
    *_, n2 = Z.zones(m, [(half, False)])
    assert n2 == 1


def _unweld(m, cut_x=0.0):
    """Faces x > cut_x : sommets dupliqués (pièce en deux morceaux non soudés, comme après une découpe)."""
    V, F = m.vertices, m.faces.copy()
    right = V[F].mean(axis=1)[:, 0] > cut_x
    used = np.unique(F[right])
    new = np.arange(len(V), len(V) + len(used))
    remap = np.arange(len(V))
    remap[used] = new
    F[right] = remap[F[right]]
    return Mesh(np.vstack([V, V[used]]), F)


def test_unwelded_seam_and_stray_piece():
    m = _unweld(_tube())
    # morceau isolé (débris) près de la courbe
    deb = pv.Sphere(radius=2, center=(20, 0, 33)).triangulate()
    V = np.vstack([m.vertices, np.asarray(deb.points, float)])
    F = np.vstack([m.faces, deb.faces.reshape(-1, 4)[:, 1:] + len(m.vertices)])
    m2 = Mesh(V, F)
    flab, vlab, barrier, edges, n = Z.zones(m2, [(_ring(0, wave=2), True), (_ring(40), True)])
    assert n >= 3
    c = m2.vertices[m2.faces].mean(axis=1)
    mid = int(np.argmin(np.linalg.norm(c - [20, 0, -30], axis=1)))
    band = Z.selection_mask(m2.faces, vlab, barrier, {int(flab[mid])})
    x = c[band, 0]
    assert x.min() > -5 and x.max() < 45
