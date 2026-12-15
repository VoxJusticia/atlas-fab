"""Lot 7C : DXF (lecture / écriture d'esquisses), propriétés de masse, mise en plan, assemblage."""
import math

import numpy as np
import pytest

from atlas_fab.core import assembly as AS
from atlas_fab.core import cadsolid as CS
from atlas_fab.core import drawing as D
from atlas_fab.core import dxf as X
from atlas_fab.core import massprops as MP
from atlas_fab.core.cad import SketchModel, _area
from atlas_fab.core.document import Document, SceneObject


@pytest.fixture(scope="module", autouse=True)
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _box(x0, y0, z0, dx, dy, dz):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), dx, dy, dz).Shape()


def _plate_and_pin():
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    plate = BRepAlgoAPI_Cut(_box(0, 0, 0, 60, 40, 10), BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(20, 20, -1), gp_Dir(0, 0, 1)), 4, 12).Shape()).Shape()
    pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), 4, 30).Shape()
    return plate, pin


def test_dxf_round_trip(tmp_path):
    m = SketchModel()
    a1, b1, a2, b2 = [m.add_point(x) for x in [(0, 5), (0, -5), (30, 5), (30, -5)]]
    m.add_arc((0, 0), a1, b1)
    m.add_arc((30, 0), b2, a2)
    m.add_line(b1, b2)
    m.add_line(a2, a1)
    m.add_circle((15, 0), 2)
    before = sorted(abs(_area(q)) for q in m.profiles()[0])
    p = tmp_path / "s.dxf"
    X.write(p, X.sketch_items(m))
    prims, k, notes = X.read(p)
    m2 = SketchModel()
    assert X.to_sketch(prims, m2) == 5
    after = sorted(abs(_area(q)) for q in m2.profiles()[0])
    assert np.allclose(before, after, rtol=1e-6)
    assert len(m2.pts) == len(m.pts)                      # extrémités communes fusionnées


def test_dxf_bulge_units_blocks(tmp_path):
    def pairs(*kv):
        return "\n".join(f"{c}\n{v}" for c, v in kv) + "\n"
    b = 0.41421356                                         # arrondi de 90°
    txt = (pairs((0, "SECTION"), (2, "HEADER"), (9, "$INSUNITS"), (70, 5), (0, "ENDSEC"),
                 (0, "SECTION"), (2, "BLOCKS"), (0, "BLOCK"), (2, "T"), (10, 0), (20, 0),
                 (0, "CIRCLE"), (8, 0), (10, 1), (20, 0), (40, 0.5), (0, "ENDBLK"), (0, "ENDSEC"),
                 (0, "SECTION"), (2, "ENTITIES"), (0, "LWPOLYLINE"), (8, 0), (90, 8), (70, 1),
                 (10, .2), (20, 0), (10, 1.8), (20, 0), (42, b), (10, 2), (20, .2), (10, 2), (20, .8), (42, b),
                 (10, 1.8), (20, 1), (10, .2), (20, 1), (42, b), (10, 0), (20, .8), (10, 0), (20, .2), (42, b),
                 (0, "INSERT"), (2, "T"), (10, 10), (20, 0), (50, 90), (0, "ENDSEC"), (0, "EOF")))
    p = tmp_path / "cm.dxf"
    p.write_text(txt)
    prims, k, notes = X.read(p)
    assert k == 10.0 and notes
    m = SketchModel()
    X.to_sketch(prims, m, fix=True)
    areas = sorted(abs(_area(q)) for q in m.profiles()[0])
    assert areas[-1] == pytest.approx(200 - (4 - math.pi) * 4, abs=0.2)    # rectangle 20×10 à coins R2
    circ = next(e for e in m.ents if e["type"] == "circle")
    assert np.allclose(m.pts[circ["c"]], (100, 10)) and m.radius(circ) == pytest.approx(5)
    assert m.dof() == 0 or m.solve()["ok"]


def test_mass_box_exact_and_mesh():
    box = _box(10, 0, 0, 60, 40, 10)
    a = MP.of_shape(box, 7.85)
    m = 24 * 7.85 / 1000
    assert a.mass == pytest.approx(188.4)
    assert np.allclose(a.center, (40, 20, 5))
    assert a.inertia[0, 0] == pytest.approx(m / 12 * (40 ** 2 + 10 ** 2))
    assert a.inertia[2, 2] == pytest.approx(m / 12 * (60 ** 2 + 40 ** 2))
    mesh = CS.mesh_of(box)
    b = MP.of_mesh(mesh.vertices, mesh.faces, 7.85)
    assert b.volume == pytest.approx(24000) and np.allclose(b.center, a.center)
    assert np.allclose(b.inertia, a.inertia, atol=1e-6)
    c = MP.combine([a, a])
    assert c.mass == pytest.approx(2 * a.mass) and np.allclose(c.inertia, 2 * a.inertia)


def test_material_of_object():
    o = SceneObject("x", CS.mesh_of(_box(0, 0, 0, 10, 10, 10)))
    assert MP.material_of(o) == ("PLA", 1.24)
    o.material = "Acier"
    assert MP.material_of(o)[1] == 7.85
    o.material = "Perso|2.5"
    assert MP.material_of(o) == ("Perso", 2.5)


def test_drawing_views_and_pdf(tmp_path):
    plate, _ = _plate_and_pin()
    obj = SceneObject("Plaque", CS.mesh_of(plate), source_brep=plate)
    views = D.views_of(obj, ["face", "dessus", "gauche", "iso"])
    lo, hi = views["face"].bounds()
    assert np.allclose(hi - lo, (60, 10), atol=1e-6)
    lo, hi = views["dessus"].bounds()
    assert np.allclose(hi - lo, (60, 40), atol=1e-6)
    assert views["face"].hidden                                      # le trou est caché vu de face
    assert any(abs(r - 4) < 1e-6 and full for _c, r, full, _m in views["dessus"].circles)
    sheet, s, notes = D.build_sheet(obj, views, "A3 paysage", None, "Plaque", "", "PLA", 29.1)
    assert s == 2 and not notes
    texts = [p[2] for p in sheet.prims if p[0] == "text"]
    assert "60" in texts and "40" in texts and "Ø8" in texts and "2:1" in texts
    pdf = tmp_path / "p.pdf"
    D.write_pdf(sheet, str(pdf))
    assert pdf.read_bytes()[:4] == b"%PDF"
    X.write(tmp_path / "p.dxf", D.dxf_items(sheet), layers=("0", "CACHEES", "COTES", "AXES", "CADRE"))
    assert X.read(tmp_path / "p.dxf")[0]


def test_assembly_mates_and_bom(tmp_path):
    plate, pin = _plate_and_pin()
    doc = Document()
    A = SceneObject("Plaque", CS.mesh_of(plate), source_brep=plate)
    B = SceneObject("Pion", CS.mesh_of(pin), source_brep=pin)
    doc.add(A)
    doc.add(B)
    B.translation = np.array([100.0, 50.0, 30.0])
    c, s_ = math.cos(math.radians(30)), math.sin(math.radians(30))
    B.rotation = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1.0]])          # pion tourné : rotation à corriger

    def bw(q):
        return B.matrix()[:3, :3] @ np.asarray(q, float) + B.matrix()[:3, 3]
    ra = AS.ref_from_pick(A, np.array([24.0, 20.0, 5.0]))
    rb = AS.ref_from_pick(B, bw([15, 0, 4]))
    assert ra["kind"] == rb["kind"] == "axis" and ra["r"] == pytest.approx(4)
    top = AS.ref_from_pick(A, np.array([50.0, 35.0, 10.0]))
    end = AS.ref_from_pick(B, bw([0, 0, 0]))
    mates = [AS.new_mate("axe", ra, rb), AS.new_mate("plaquer", top, end)]
    assert AS.solve(doc, mates) == []
    v = B.world_mesh().vertices
    assert np.allclose(v.min(0)[:2], (16, 16), atol=1e-2) and np.allclose(v.max(0)[:2], (24, 24), atol=1e-2)
    assert v.min(0)[2] == pytest.approx(10, abs=1e-6) and v.max(0)[2] == pytest.approx(40, abs=1e-6)
    assert all(AS.mate_error(m, A, B) < 1e-6 for m in mates)
    rows = AS.bom(doc.objects)
    assert [r[1] for r in rows] == ["Pion", "Plaque"] and all(r[2] == 1 for r in rows)
    assert AS.export_step(tmp_path / "a.step", doc.objects) == []
    assert (tmp_path / "a.step").stat().st_size > 1000


def test_bom_groups_copies():
    plate, _ = _plate_and_pin()
    objs = [SceneObject(n, CS.mesh_of(plate), source_brep=plate) for n in ("Vis", "Vis (2)", "Vis (3)")]
    rows = AS.bom(objs)
    assert len(rows) == 1 and rows[0][1] == "Vis" and rows[0][2] == 3
    assert rows[0][5] == pytest.approx(3 * rows[0][4])
