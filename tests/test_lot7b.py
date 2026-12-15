"""Lot 7B : perçages, congés / chanfreins / coque, répétitions, variables, plans de construction."""
import numpy as np
import pytest

from atlas_fab.core import cadsolid as CS
from atlas_fab.core import params as PR
from atlas_fab.core import planes as PL
from atlas_fab.core.cad import SketchObject
from atlas_fab.core.sketch import preset_plane

F = CS.new_feature
V0 = 60 * 40 * 10


@pytest.fixture(scope="module", autouse=True)
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def part():
    base = SketchObject("b", preset_plane("XY (dessus)", 0.0))
    m = base.model
    p = [m.add_point(q) for q in [(0, 0), (60, 0), (60, 40), (0, 40)]]
    for i in range(4):
        m.add_line(p[i], p[(i + 1) % 4])
    top = SketchObject("h", preset_plane("XY (dessus)", 10.0))
    top.model.add_ent("point", p=top.model.add_point((10, 10)))
    e1 = F("extrude", "E", base.uid, dict(distance=10), "new")
    return base, top, {base.uid: base, top.uid: top}, e1


def _vol(feats, sks, **kw):
    body, st = CS.rebuild(dict(base=None, features=feats), sks, **kw)
    assert all(x == "ok" for x in st), st
    return CS.volume(body)


def test_holes(part):
    base, top, sks, e1 = part
    h = F("hole", "H", top.uid, dict(type="Simple", diameter=5, through=True), "cut")
    assert _vol([e1, h], sks) == pytest.approx(V0 - np.pi * 6.25 * 10, rel=1e-6)
    h = F("hole", "H", top.uid, dict(type="Simple", diameter=5, depth=6, tip=False), "cut")
    assert _vol([e1, h], sks) == pytest.approx(V0 - np.pi * 6.25 * 6, rel=1e-6)
    h = F("hole", "H", top.uid, dict(type="Lamage", diameter=5.5, through=True, cb_d=10, cb_depth=5.4), "cut")
    assert _vol([e1, h], sks) == pytest.approx(V0 - np.pi * 2.75 ** 2 * 4.6 - np.pi * 25 * 5.4, rel=1e-6)
    h = F("hole", "H", top.uid, dict(type="Fraisage", diameter=5.5, through=True, cs_d=10.4, cs_angle=90), "cut")
    rk, r = 5.2, 2.75
    hk = rk - r
    cone = np.pi * hk / 3 * (rk ** 2 + rk * r + r ** 2)
    assert _vol([e1, h], sks) == pytest.approx(V0 - cone - np.pi * r * r * (10 - hk), rel=1e-6)
    assert CS.THREADS["M6"][1] == 5.0 and "M6" in CS.hole_label(dict(type="Taraudé", thread="M6", diameter=5))


def test_patterns_and_mirror(part):
    base, top, sks, e1 = part
    h = F("hole", "H", top.uid, dict(type="Simple", diameter=5, through=True), "cut")
    pat = F("pattern", "P", None, dict(type="Linéaire", features=[h["id"]], axis="X", count=4, spacing=12,
                                       axis2="Y", count2=2, spacing2=20), "add")
    assert _vol([e1, h, pat], sks) == pytest.approx(V0 - 8 * np.pi * 6.25 * 10, rel=1e-6)
    pc = F("pattern", "P", None, dict(type="Circulaire", features=[h["id"]], axis="Z", center=(30, 20, 0),
                                      count=2), "add")       # 2e trou en (50, 30), dans la pièce
    assert _vol([e1, h, pc], sks) == pytest.approx(V0 - 2 * np.pi * 6.25 * 10, rel=1e-6)
    mi = F("pattern", "M", None, dict(type="Symétrie", whole_body=True, axis="X", offset=0), "add")
    assert _vol([e1, h, mi], sks) == pytest.approx(2 * (V0 - np.pi * 6.25 * 10), rel=1e-6)
    # répétition d'une fonction absente : erreur claire, pas de plantage
    bad = F("pattern", "P", None, dict(type="Linéaire", features=["nope"], count=2), "add")
    _b, st = CS.rebuild(dict(base=None, features=[e1, bad]), sks)
    assert st[1].startswith("erreur")


def test_fillet_chamfer_shell_follow_changes(part):
    base, top, sks, e1 = part
    fil = F("fillet", "C", None, dict(radius=3, edges=[[0, 0, 5], [60, 0, 5]]), "add")
    assert _vol([e1, fil], sks) == pytest.approx(V0 - 2 * (9 - np.pi * 9 / 4) * 10, rel=1e-6)
    ch = F("chamfer", "C", None, dict(distance=2, edges=[[30, 0, 10]]), "add")
    assert _vol([e1, ch], sks) == pytest.approx(V0 - 2 * 60, rel=1e-6)
    sh = F("shell", "S", None, dict(thickness=2, faces=[dict(p=[30, 20, 10], n=[0, 0, 1])]), "add")
    assert _vol([e1, sh], sks) == pytest.approx(V0 - 56 * 36 * 8, rel=1e-6)
    # la pièce s'élargit (cote d'esquisse) : les arêtes du congé sont retrouvées
    for pid, q in base.model.pts.items():
        if q[0] > 59:
            base.model.pts[pid] = q + np.array([2.0, 0])
    assert _vol([e1, fil], sks) == pytest.approx(62 * 400 - 2 * (9 - np.pi * 9 / 4) * 10, rel=1e-6)
    too_big = F("fillet", "C", None, dict(radius=45, edges=[[0, 0, 5]]), "add")
    _b, st = CS.rebuild(dict(base=None, features=[e1, too_big]), sks)
    assert st[1].startswith("erreur")


def test_variables_drive_features(part):
    base, top, sks, e1 = part
    vals, err = PR.solve_table([dict(name="L", expr="60"), dict(name="e", expr="L / 20"),
                                dict(name="x", expr="y + 1"), dict(name="y", expr="x")])
    assert vals == {"L": 60.0, "e": 3.0} and set(err) == {"x", "y"}
    e1["exprs"] = {"distance": "e * 4"}
    assert _vol([e1], sks, values=vals) == pytest.approx(2400 * 12, rel=1e-6)
    pat = F("pattern", "P", None, dict(type="Linéaire", whole_body=True, axis="X", count=2, spacing=100), "add")
    pat["exprs"] = {"count": "e"}
    CS.rebuild(dict(base=None, features=[e1, pat]), sks, values=vals)
    assert pat["params"]["count"] == 3 and isinstance(pat["params"]["count"], int)
    assert PR.evaluate("2,5 * 2") == 5 and PR.evaluate("max(3, 4) + sqrt(16)") == 8
    assert PR.evaluate("cos(60)") == pytest.approx(0.5)
    with pytest.raises(PR.ExprError):
        PR.evaluate("__import__('os')")
    with pytest.raises(PR.ExprError):
        PR.evaluate("L * 2", {})


def test_construction_planes():
    pm = {}
    a = PL.new_plane("P1", "offset", base="XY (dessus)", offset=15.0)
    pm[a["id"]] = a
    b = PL.new_plane("P2", "angle", base=a["id"], axis="u", angle=90.0, offset=0.0)
    pm[b["id"]] = b
    pa, pb = PL.plane_of(a, pm), PL.plane_of(b, pm)
    assert pa.origin == pytest.approx([0, 0, 15]) and pa.n == pytest.approx([0, 0, 1])
    assert pb.origin == pytest.approx([0, 0, 15]) and abs(pb.n @ [0, 1, 0]) == pytest.approx(1)
    c = PL.new_plane("P3", "3pts", pts=[[0, 0, 5], [10, 0, 5], [0, 10, 5]])
    assert PL.plane_of(c).origin == pytest.approx([0, 0, 5]) and PL.plane_of(c).n == pytest.approx([0, 0, 1])
    a["exprs"] = {"offset": "H + 1"}
    assert PL.plane_of(a, pm, {"H": 9}).origin == pytest.approx([0, 0, 10])
    assert PL.dependents([a, b, c], a["id"]) == [b["id"]]
    with pytest.raises(ValueError):
        PL.plane_of(PL.new_plane("x", "3pts", pts=[[0, 0, 0], [1, 1, 1], [2, 2, 2]]))


def test_expr_spin():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from atlas_fab.ui import expr_spin as E
    E.VALUES["get"] = lambda: {"L": 60.0}
    s = E.ExprSpin()
    s.setRange(0, 1e5)
    s.setSuffix(" mm")
    s.setValue(10)
    s.lineEdit().selectAll()
    QTest.keyClicks(s.lineEdit(), "L/2+3")
    QTest.keyClick(s.lineEdit(), Qt.Key_Return)
    assert s.value() == 33 and s.expr() == "L/2+3"
    s.stepUp()
    assert s.expr() is None
    E.VALUES["get"] = lambda: {}


def test_edge_signature_survives_big_resize(part):
    base, top, sks, e1 = part
    body, _ = CS.rebuild(dict(base=None, features=[e1]), sks)
    sig_edges = [CS.edge_signature(body, CS.nearest(body, q, "edge")[0]) for q in ([0, 40, 5], [60, 0, 5])]
    top_face = CS.nearest(body, [30, 20, 10], "face")[0]
    sig_face = CS.face_signature(body, top_face)
    fil = F("fillet", "C", None, dict(radius=4, edges=sig_edges), "add")
    sh = F("shell", "S", None, dict(thickness=2, faces=[sig_face]), "add")
    for pid, q in base.model.pts.items():          # 60 -> 80 mm : l'arête x = 60 part à x = 80
        if q[0] > 59:
            base.model.pts[pid] = q + np.array([20.0, 0])
    ring = 2 * (16 - np.pi * 4)                     # 2 congés R4 sur 10 mm de haut
    assert _vol([e1, fil], sks) == pytest.approx(80 * 40 * 10 - ring * 10, rel=1e-6)
    b, _ = CS.rebuild(dict(base=None, features=[e1]), sks)         # corps avant le congé
    e = CS.find_edges(b, [sig_edges[1]])[0]
    assert CS.edge_mid(e) == pytest.approx([80, 0, 5])
    assert _vol([e1, sh], sks) == pytest.approx(80 * 40 * 10 - 76 * 36 * 8, rel=1e-6)
