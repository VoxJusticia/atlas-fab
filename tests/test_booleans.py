"""Booléens (Manifold) et remaillage local de la zone de coupe."""
import numpy as np
import pytest

from atlas_fab.ops import mesh_ops as mo


def _valid(m):
    assert m.boundary_edge_count() == 0
    m.to_manifold()          # lève ValueError si le solide n'est pas valide


@pytest.mark.parametrize("kind,expected", [
    ("union", 24000 + np.pi * 36 * 60 - np.pi * 36 * 20),
    ("difference", 24000 - np.pi * 36 * 20),
    ("intersection", np.pi * 36 * 20),
])
def test_box_cylinder(box, cylinder, kind, expected):
    out = mo._boolean(kind)(box, cylinder, cleanup=True)
    _valid(out)
    # cylindre à 128 pans : aire du polygone ≈ 0,04 % sous celle du cercle
    assert abs(out.volume() - expected) / expected < 0.005


def test_cut_zone_only_new_vertices(box, cylinder):
    """Seuls les triangles qui touchent un point d'intersection sont « coupés » (pas toute une face plane)."""
    ma, mb = box.to_manifold().as_original(), cylinder.to_manifold().as_original()
    mm = (ma - mb).to_mesh64()
    from atlas_fab.core.mesh import Mesh
    out = Mesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts))
    cut = mo._cut_faces(mm, {ma.original_id(): box, mb.original_id(): cylinder}, out)
    assert 0 < cut.sum() < out.n_faces


def test_remesh_keeps_solid(sphere):
    """Remaillage de la coupe sur des sphères fines : résultat fermé, valide, volume inchangé (< 0,5 %)."""
    from atlas_fab.core.mesh import Mesh
    b = Mesh(sphere.vertices * 0.8 + [7, 0, 0], sphere.faces)
    raw = mo._boolean("difference")(sphere, b, cleanup=False)
    out = mo._boolean("difference")(sphere, b, cleanup=True)
    _valid(out)
    assert abs(out.volume() - raw.volume()) / raw.volume() < 0.005


def test_disjoint_union_and_empty_intersection(box):
    from atlas_fab.core.mesh import Mesh
    far = Mesh(box.vertices + [500, 0, 0], box.faces)
    assert abs(mo._boolean("union")(box, far).volume() - 2 * 24000) < 1e-6
    with pytest.raises(ValueError):
        mo._boolean("intersection")(box, far)
