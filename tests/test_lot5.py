"""Comparaison à une référence (rapport), préparation à l'impression (surplombs, orientation, creusage)."""
import numpy as np
import pytest

from atlas_fab.core import printprep as pp
from atlas_fab.core.compare import compare
from atlas_fab.core.mesh import Mesh

from conftest import noisy


def test_compare_identical_is_conform(fillet_part):
    mesh, _ = fillet_part
    c = compare(mesh, mesh, 0.01)
    assert c.stats["conform"] and c.stats["inside"] == pytest.approx(1.0)
    assert c.stats["hausdorff"] < 1e-6


def test_compare_detects_extra_material(fillet_part):
    """Pièce grossie de 0,2 mm partout : écart moyen ≈ +0,2, tout « en trop » avec une tolérance de 0,1."""
    from atlas_fab.ops.offset_ops import offset_mesh
    mesh, _ = fillet_part
    big = offset_mesh(mesh, 0.2, 0.0, True)
    c = compare(big, mesh, 0.1)
    assert c.stats["mean"] == pytest.approx(0.2, abs=0.05)
    assert c.stats["above"] > 0.9 and not c.stats["conform"]


def test_compare_pdf(fillet_part, tmp_path):
    from atlas_fab.ui.compare_dialog import write_pdf
    mesh, _ = fillet_part
    c = compare(noisy(mesh, 0.02), mesh, 0.05)
    p = tmp_path / "rapport.pdf"
    write_pdf(str(p), c, "scan", "CAO", [], 0.15)
    assert p.read_bytes()[:4] == b"%PDF" and p.stat().st_size > 2000


def test_overhangs_box(box):
    codes = pp.overhang_codes(box, 45.0)
    v, f = box.vertices, box.faces
    bottom = (v[f][:, :, 2] < v[:, 2].min() + 1e-9).all(axis=1)
    assert (codes[bottom] == 3).all() and (codes[~bottom] == 0).all()


def test_auto_orientation_finds_flat_base(fillet_part):
    mesh, _ = fillet_part
    R = pp.rotation_to([0, 0, -1], [0.3, 0.8, -0.5])
    tilted = Mesh(mesh.vertices @ R.T, mesh.faces)
    best = pp.orientations(tilted, 45.0)[0]
    assert best.support_area < 1.0 and best.height == pytest.approx(25.0, abs=0.01)
    out = pp.oriented(tilted, best)
    assert out.vertices[:, 2].min() == pytest.approx(0.0, abs=1e-9)
    assert abs(out.volume()) == pytest.approx(abs(mesh.volume()), rel=1e-9)


def test_hollow_with_drain_holes(fillet_part):
    mesh, _ = fillet_part
    out = pp.hollow_with_holes(mesh, 2.0, 2, 3.0)
    assert out.boundary_edge_count() == 0
    assert abs(out.volume()) < 0.6 * abs(mesh.volume())
    # cavité ouverte par les trous : une seule coque (la cavité fermée en ferait deux)
    import trimesh
    assert len(trimesh.Trimesh(out.vertices, out.faces, process=False).split(only_watertight=False)) == 1
