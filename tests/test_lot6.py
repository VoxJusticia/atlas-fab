"""Lot 6 : cotes persistantes, gros maillages, trancheur, rectification par zones, bibliothèque, quads SubD,
sculpture (masque, symétrie), cube de vue, historique rejouable."""
from __future__ import annotations

import json
import zipfile

import numpy as np
import pytest

from atlas_fab.core.mesh import Mesh


# ------------------------------------------------------------------ cotes
def test_dims_follow_object_and_csv(box):
    from atlas_fab.core import dims as D
    from atlas_fab.core.document import SceneObject
    obj = SceneObject(name="Bloc", mesh=box)
    d = D.from_measure(dict(kind="distance", points=[[0, 0, 0], [10, 0, 0]]), obj, 1)
    obj.dims.append(d)
    r = D.rows([obj])
    assert r[0][1] == "Cote 1" and r[0][3] == pytest.approx(10.0)
    csv = D.to_csv([obj])
    assert "10,0000" in csv and csv.startswith("Objet;Cote")


def test_dims_saved_in_project(box, tmp_path):
    from atlas_fab.core import project
    from atlas_fab.core.document import SceneObject
    obj = SceneObject(name="Bloc", mesh=box)
    obj.dims.append(dict(kind="distance", name="Longueur", visible=True, points=[[0, 0, 0], [40, 0, 0]]))
    obj.mask = np.zeros(box.n_vertices, bool)
    obj.mask[:3] = True
    p = tmp_path / "p.atlas"
    project.save(p, [obj], obj, {})
    objs, _, _ = project.load(p)
    o2 = objs[0]
    assert o2.dims[0]["name"] == "Longueur"
    assert o2.mask is not None and o2.mask.sum() == 3


def test_pdf_with_dims(fillet_part, tmp_path):
    from PySide6.QtGui import QImage
    from atlas_fab.core.compare import compare
    from atlas_fab.ui.compare_dialog import write_pdf
    mesh, _ = fillet_part
    c = compare(mesh, mesh, 0.1)
    img = QImage(200, 150, QImage.Format_RGB32)
    img.fill(0xffffff)
    p = tmp_path / "r.pdf"
    write_pdf(str(p), c, "A", "B", [("Iso", img)], 0.3,
              [("A", "Cote 1", "Distance", 12.5, "mm", "ΔX +12,5")])
    assert p.stat().st_size > 1000


# ------------------------------------------------------------------ gros maillages
def test_bigmesh_reduce_bounded_deviation(sphere):
    from atlas_fab.core import bigmesh
    out, info = bigmesh.reduce(sphere, sphere.n_faces // 4, 0.05)
    assert out.n_faces <= sphere.n_faces // 2
    assert info["deviation"] <= 0.06


# ------------------------------------------------------------------ trancheur
def test_slicer_3mf(box, tmp_path, monkeypatch):
    from atlas_fab.core import slicer
    from atlas_fab.core.formats import Part
    monkeypatch.setattr(slicer, "export_dir", lambda: tmp_path)
    p = slicer.write_3mf([Part("a", box, "#7768D0"), Part("b", box, "#C83232")], "essai")
    assert p.exists()
    with zipfile.ZipFile(p) as z:
        assert any(n.endswith(".model") for n in z.namelist())
    assert slicer.slicer_name(r"C:\Program Files\Prusa3D\PrusaSlicer\prusa-slicer.exe") == "PrusaSlicer"
    assert isinstance(slicer.find_all(), list)


# ------------------------------------------------------------------ rectification
def _cyl():
    from atlas_fab.core import library as L
    m = L.build("cylinder", d=60, h=200)
    from atlas_fab.ops import REGISTRY
    return REGISTRY["refine"].func(m, max_length=6.0)


def test_rectify_percent_radial():
    from atlas_fab.core import rectify as R
    m = _cyl()
    c = m.vertices[m.faces].mean(1)
    zone = (c[:, 2] > 80) & (c[:, 2] < 120)
    out = R.rectify(m, [R.Zone("z", zone, 5.0, "%", 0.0)])
    v = out.vertices
    mid = np.abs(v[:, 2] - 100) < 15
    r = np.linalg.norm(v[mid, :2], axis=1)
    side = r > 25
    assert np.median(r[side]) == pytest.approx(31.5, abs=0.3)          # 30 mm × 1,05
    far = np.abs(v[:, 2] - 100) > 60
    assert np.allclose(v[far], m.vertices[far])                      # hors zone : inchangé


def test_rectify_mm_and_blend():
    from atlas_fab.core import rectify as R
    m = _cyl()
    c = m.vertices[m.faces].mean(1)
    zone = (c[:, 2] > 90) & (c[:, 2] < 110)
    out = R.rectify(m, [R.Zone("z", zone, -5.0, "mm", 20.0)])
    d = np.linalg.norm(out.vertices - m.vertices, axis=1)
    assert d.max() == pytest.approx(5.0, abs=0.3)
    w = R.zone_weights(m, zone, 20.0)
    assert w.max() == 1.0 and 0 < w[(w > 0) & (w < 1)].mean() < 1


# ------------------------------------------------------------------ bibliothèque
def test_library_shapes_closed():
    from atlas_fab.core import library as L
    for s in L.SHAPES:
        m = L.build(s.key)
        assert m.n_faces > 0 and m.boundary_edge_count() == 0, s.key
        assert m.vertices[:, 2].min() == pytest.approx(0.0, abs=1e-6), s.key


def test_library_user_models(box, tmp_path):
    from atlas_fab.core import library as L
    L.save_user_model("Mon bloc", box, folder=tmp_path)
    L.save_user_model("Mon bloc", box, folder=tmp_path)
    models = L.user_models(tmp_path)
    assert len(models) == 2
    m = L.load_user_model(models[0])
    assert m.n_faces == box.n_faces
    meta = json.loads(open(models[0]["meta"], encoding="utf-8").read())
    assert meta["size"] == [40.0, 30.0, 20.0]
    L.delete_user_model(models[0])
    assert len(L.user_models(tmp_path)) == 1


# ------------------------------------------------------------------ quads + SubD
def test_quad_subd(sphere):
    from atlas_fab.ops import REGISTRY
    out = REGISTRY["quad_subd"].func(sphere, length=2.0, levels=1)
    assert out.boundary_edge_count() == 0
    assert abs(out.volume()) == pytest.approx(abs(sphere.volume()), rel=0.05)


# ------------------------------------------------------------------ sculpture
def test_sculpt_mask_and_mirror(sphere):
    from atlas_fab.core.sculpt import SculptStroke, mirror
    mask = sphere.vertices[:, 0] > 0
    st = SculptStroke(sphere.vertices, sphere.faces, mask)
    p = sphere.vertices[np.argmax(sphere.vertices[:, 2])]
    st.dab(p, 6.0, 1.0, "Gonfler", "Douce", False, np.array([0, 0, -1.0]))
    moved = np.linalg.norm(st.v - sphere.vertices, axis=1) > 1e-9
    assert moved.any() and not (moved & mask).any()
    assert np.allclose(mirror([1.0, 2, 3], 0, 0.5), [0, 2, 3])
    assert np.allclose(mirror([1.0, 2, 3], 1, None), [1, -2, 3])


# ------------------------------------------------------------------ cube de vue
def test_viewcube_regions():
    from atlas_fab.viewer.viewcube import region_at
    assert region_at([1, 0, 0]) == (1, 0, 0)                 # face
    assert region_at([1, 0.95, 0]) == (1, 1, 0)              # arête
    assert region_at([1, -0.95, 0.95]) == (1, -1, 1)         # coin


# ------------------------------------------------------------------ historique rejouable
def test_history_replay_recomputes_following_steps(qt_app, sphere, monkeypatch):
    from atlas_fab.app import MainWindow
    from atlas_fab.core.document import SceneObject
    from atlas_fab.ops import REGISTRY
    w = MainWindow()
    w.tasks.run = lambda title, fn, done, err=None: done(fn(), 0.0)
    monkeypatch.setattr(w, "_exec_beside_view", lambda dlg, **k: True)
    w.doc.add(SceneObject(name="S", mesh=sphere))
    w.doc.clear_history()
    w.run_operation(REGISTRY["smooth"], preset=dict(params=dict(method="Laplacien", iterations=2, intensity=0.5)))
    w.run_operation(REGISTRY["simplify"], preset=dict(params={p.key: p.default for p in REGISTRY["simplify"].params}))
    assert len(w.doc._undo) == 2 and w.doc.step_recipe(0)["op"] == "smooth"
    before = w.doc.active.mesh.vertices.copy()
    w.doc.step_recipe(0)["params"]["iterations"] = 40         # nouveaux réglages de l'étape 1
    w.replay_step(0)
    assert len(w.doc._undo) == 2                              # étape 2 recalculée derrière
    assert w.doc.step_recipe(1)["op"] == "simplify"
    after = w.doc.active.mesh.vertices
    assert after.shape != before.shape or not np.allclose(after, before)
    w.doc.modified = False
    w.close()
