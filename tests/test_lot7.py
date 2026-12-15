"""Lot 7A : moteur solide paramétrique, arbre de construction, outils et cotes d'esquisse."""
import numpy as np
import pytest

from atlas_fab.core import cadsolid as CS
from atlas_fab.core import sketch_ops as SO
from atlas_fab.core.cad import SketchModel, SketchObject
from atlas_fab.core.sketch import preset_plane


@pytest.fixture(scope="module", autouse=True)
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _sk(m=None, plane="XY (dessus)", off=0.0):
    return SketchObject("t", preset_plane(plane, off), m or SketchModel())


def _rect(m, x0, y0, x1, y1):
    p = [m.add_point(q) for q in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]
    return [m.add_line(p[i], p[(i + 1) % 4]) for i in range(4)]


# ------------------------------------------------------------------ moteur solide
def test_extrude_with_hole_exact():
    m = SketchModel()
    _rect(m, 0, 0, 40, 30)
    m.add_circle((20, 15), 5)
    v = CS.volume(CS.tool_shape(_sk(m), "extrude", dict(distance=10)))
    assert v == pytest.approx(40 * 30 * 10 - np.pi * 25 * 10, rel=1e-6)


def test_revolve_and_ellipse():
    m = SketchModel()
    _rect(m, 10, 0, 20, 30)
    v = CS.volume(CS.tool_shape(_sk(m, "XZ (face)"), "revolve", dict(axis="v", angle=360)))
    assert v == pytest.approx(np.pi * 300 * 30, rel=1e-6)
    m = SketchModel()
    m.add_ent("ellipse", c=m.add_point((0, 0)), p=m.add_point((20, 0)), b=10.0)
    assert CS.volume(CS.tool_shape(_sk(m), "extrude", dict(distance=1))) == pytest.approx(np.pi * 200, rel=1e-6)


def test_closed_spline_profile():
    m = SketchModel()
    ids = [m.add_point(q) for q in [(0, 0), (10, -5), (20, 0), (10, 8)]]
    m.add_ent("spline", pts=ids + [ids[0]], p1=ids[0], p2=ids[0])
    polys, _ = m.profiles()
    assert len(polys) == 1
    assert CS.volume(CS.tool_shape(_sk(m), "extrude", dict(distance=2))) > 100


def test_tree_rebuild_suppress_and_error():
    sk1 = _sk()
    _rect(sk1.model, 0, 0, 40, 30)
    sk2 = _sk(off=10.0)
    circ = sk2.model.add_circle((20, 15), 5)
    sks = {sk1.uid: sk1, sk2.uid: sk2}
    cad = dict(base=None, features=[CS.new_feature("extrude", "E1", sk1.uid, dict(distance=10), "new"),
                                    CS.new_feature("pocket", "P1", sk2.uid, dict(through=True), "cut")])
    body, st = CS.rebuild(cad, sks)
    assert st == ["ok", "ok"]
    assert CS.volume(body) == pytest.approx(12000 - np.pi * 250, rel=1e-6)
    # modifier l'esquisse (cote) : la pièce suit
    circ["r"] = 8.0
    body, _ = CS.rebuild(cad, sks)
    assert CS.volume(body) == pytest.approx(12000 - np.pi * 640, rel=1e-6)
    # désactiver la poche
    cad["features"][1]["suppressed"] = True
    body, st = CS.rebuild(cad, sks)
    assert st[1] == "désactivée" and CS.volume(body) == pytest.approx(12000, rel=1e-6)
    # esquisse manquante -> erreur, pas de plantage
    cad["features"][1]["suppressed"] = False
    body, st = CS.rebuild(cad, {sk1.uid: sk1})
    assert st[0] == "ok" and st[1].startswith("erreur")


def test_document_set_cad_and_project_roundtrip(tmp_path):
    from atlas_fab.core import project
    from atlas_fab.core.document import Document, SceneObject
    sk = _sk()
    _rect(sk.model, 0, 0, 20, 10)
    cad = dict(base=None, features=[CS.new_feature("extrude", "E1", sk.uid, dict(distance=5), "new")])
    shape, _ = CS.rebuild(cad, {sk.uid: sk})
    doc = Document()
    obj = SceneObject("Pièce", CS.mesh_of(shape), source_brep=shape)
    obj.cad = cad
    doc.add(obj)
    obj.translation = obj.translation + np.array([100.0, 0, 0])
    w0 = obj.world_mesh().vertices.min(axis=0)
    cad2 = CS.copy_cad(cad)
    cad2["features"][0]["params"]["distance"] = 8
    s2, _ = CS.rebuild(cad2, {sk.uid: sk})
    doc.set_cad(obj, cad2, s2, CS.mesh_of(s2), "test")
    assert np.allclose(obj.world_mesh().vertices.min(axis=0), w0, atol=1e-6)     # placement conservé
    assert obj.world_mesh().vertices[:, 2].max() - w0[2] == pytest.approx(8, abs=1e-6)
    doc.undo()
    assert obj.cad["features"][0]["params"]["distance"] == 5
    p = tmp_path / "a.atlas"
    project.save(str(p), doc.objects, None, {"sketches": [sk.to_dict()]})
    objs, _a, view = project.load(str(p))
    o = objs[0]
    assert o.cad is not None and o.cad["features"][0]["sketch"] == sk.uid
    sk_back = SketchObject.from_dict(view["sketches"][0])
    body, st = CS.rebuild(o.cad, {sk_back.uid: sk_back})
    assert st == ["ok"] and CS.volume(body) == pytest.approx(1000, rel=1e-6)


# ------------------------------------------------------------------ outils d'esquisse
def test_trim_middle_of_line():
    m = SketchModel()
    a = m.add_line(m.add_point((0, 0)), m.add_point((30, 0)))
    m.add_line(m.add_point((10, -5)), m.add_point((10, 5)))
    m.add_line(m.add_point((20, -5)), m.add_point((20, 5)))
    SO.trim(m, a["id"], (15, 0))
    hor = [e for e in m.ents if e["type"] == "line" and abs(m.pts[e["p1"]][1]) < 1e-9
           and abs(m.pts[e["p2"]][1]) < 1e-9]
    lens = sorted(np.linalg.norm(m.pts[e["p2"]] - m.pts[e["p1"]]) for e in hor)
    assert lens == pytest.approx([10, 10])


def test_trim_circle_to_arc_and_extend():
    m = SketchModel()
    c = m.add_circle((0, 0), 10)
    m.add_line(m.add_point((-20, 0)), m.add_point((20, 0)))
    SO.trim(m, c["id"], (0, 10))           # retire le demi-cercle du haut
    arcs = [e for e in m.ents if e["type"] == "arc"]
    assert len(arcs) == 1 and m.arc_angles(arcs[0])[1] == pytest.approx(np.pi)
    m = SketchModel()
    ln = m.add_line(m.add_point((0, 0)), m.add_point((5, 0)))
    m.add_line(m.add_point((12, -5)), m.add_point((12, 5)))
    SO.extend(m, ln["id"], (5, 0))
    assert m.pts[ln["p2"]] == pytest.approx([12, 0])


def test_chamfer_offset_mirror_pattern():
    m = SketchModel()
    _rect(m, 0, 0, 20, 10)
    corner = next(p for p, q in m.pts.items() if np.allclose(q, (20, 10)))
    SO.chamfer(m, corner, 2.0)
    assert len([e for e in m.ents if e["type"] == "line"]) == 5
    from atlas_fab.core.cad import _area
    assert abs(_area(m.profiles()[0][0])) == pytest.approx(200 - 2, abs=1e-6)
    # décalage d'un rectangle vers l'extérieur
    m = SketchModel()
    ls = _rect(m, 0, 0, 20, 10)
    SO.offset(m, [e["id"] for e in ls], 2.0)
    assert m.solve()["ok"]
    areas = sorted(abs(_area(q)) for q in m.profiles()[0])
    assert areas[-1] == pytest.approx(24 * 14, rel=1e-6)
    # symétrie par un axe de construction
    m = SketchModel()
    c = m.add_circle((5, 3), 2)
    ax = m.add_line(m.add_point((0, -10)), m.add_point((0, 10)), True)
    made = SO.mirror(m, [c["id"]], ax["id"])
    assert m.pts[made[0]["c"]] == pytest.approx([-5, 3])
    assert m.solve()["ok"]
    # répétitions
    m = SketchModel()
    c = m.add_circle((10, 0), 1)
    SO.pattern_circular(m, [c["id"]], 6, (0, 0))
    assert len([e for e in m.ents if e["type"] == "circle"]) == 6
    SO.pattern_linear(m, [c["id"]], 3, 0, 5, 2, 5, 0)
    assert len([e for e in m.ents if e["type"] == "circle"]) == 6 + 5


def test_new_dimensions_solve():
    m = SketchModel()
    a = m.add_line(m.add_point((0, 0)), m.add_point((20, 0)))
    b = m.add_line(m.add_point((0, 7)), m.add_point((20, 7.5)))
    m.add_con("parallel", [a["id"], b["id"]])
    m.add_con("ldistance", [a["id"], b["id"]], 12.0)
    assert m.solve()["ok"]
    mid = (m.pts[b["p1"]] + m.pts[b["p2"]]) / 2
    assert SO._cross(m.pts[a["p2"]] - m.pts[a["p1"]], mid - m.pts[a["p1"]]) / \
        np.linalg.norm(m.pts[a["p2"]] - m.pts[a["p1"]]) == pytest.approx(12, abs=1e-6)
    c1, c2 = m.add_circle((40, 0), 2), m.add_circle((50, 3), 2)
    m.add_con("cdistance", [c1["id"], c2["id"]], 25.0)
    pt = m.add_point((5, 30))
    m.add_con("pdistance", [pt, a["id"]], 4.0)
    assert m.solve()["ok"]
    assert np.linalg.norm(m.pts[c1["c"]] - m.pts[c2["c"]]) == pytest.approx(25, abs=1e-6)
    # sérialisation des nouveaux types
    m2 = SketchModel.from_dict(m.to_dict())
    assert {c["type"] for c in m2.cons} >= {"ldistance", "cdistance", "pdistance"}


def test_project_shape_edges_fixed():
    sk = _sk()
    _rect(sk.model, 0, 0, 30, 20)
    sk.model.add_circle((15, 10), 4)
    shape = CS.tool_shape(sk, "extrude", dict(distance=5))
    m = SketchModel()
    n = SO.project_shape(m, shape, preset_plane("XY (dessus)", 5.0), only_in_plane=True)
    assert n == 5                                   # 4 arêtes + le cercle du dessus
    assert all(e.get("ref") for e in m.ents)
    # références immobiles : une contrainte qui voudrait les bouger échoue
    ln = next(e for e in m.ents if e["type"] == "line")
    m.add_con("length", [ln["id"]], 50.0)
    assert not m.solve()["ok"]
    m2 = SketchModel.from_dict(m.to_dict())
    assert m2.fixed_pts.keys() == m.fixed_pts.keys()


def test_text_profile_has_holes():
    m = SketchModel()
    m.add_ent("text", p=m.add_point((0, 0)), text="O", height=10.0, font="Arial")
    polys = m.text_polys(m.ents[0])
    assert len(polys) == 2
    from atlas_fab.core.cad import _area
    expect = abs(_area(polys[0])) - abs(_area(polys[1])) if abs(_area(polys[0])) > abs(_area(polys[1])) else \
        abs(_area(polys[1])) - abs(_area(polys[0]))
    assert CS.volume(CS.tool_shape(_sk(m), "extrude", dict(distance=1))) == pytest.approx(expect, rel=2e-2)
