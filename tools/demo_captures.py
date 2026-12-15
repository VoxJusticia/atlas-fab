"""Captures et animations de démonstration pour la documentation (docs/img/).

Tout est généré par le code : forme organique synthétique, pièce CAO, petit assemblage. Aucun scan réel.
Usage : .venv\\Scripts\\python tools\\demo_captures.py   (la fenêtre s'ouvre, se pilote seule puis se ferme)
Les réglages de l'utilisateur ne sont pas modifiés et les fichiers de récupération sont effacés."""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "img"
OUT.mkdir(parents=True, exist_ok=True)

import numpy as np  # noqa: E402
import pyvista as pv  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

from atlas_fab import app as A  # noqa: E402
from atlas_fab.ui import recovery as RC  # noqa: E402

RC.Recovery.offer_restore = lambda self: None
A.MainWindow._first_tour = lambda self: None

from atlas_fab.core import cadsolid as CS  # noqa: E402
from atlas_fab.core.cad import SketchObject  # noqa: E402
from atlas_fab.core.curves import Curve  # noqa: E402
from atlas_fab.core.document import SceneObject  # noqa: E402
from atlas_fab.core.mesh import Mesh  # noqa: E402
from atlas_fab.core.sketch import preset_plane  # noqa: E402
from atlas_fab.ops.base import REGISTRY  # noqa: E402

WIDTH = 1600                      # largeur des images (px)
TABS = {"Accueil": 0, "Sélection": 1, "Modifier": 2, "Courbes": 3, "Maillage": 4, "CAO": 5, "Impression": 6,
        "Orthoprothèse": 7, "Analyse": 8}
LOG = []

qa = QApplication.instance() or QApplication(sys.argv)
settings_keys = ("view/grid", "ui/tour_done", "drawing/author", "compare/tol")
_saved = {k: QSettings("Atlas", "Atlas").value(k) for k in settings_keys}
from atlas_fab.ui import theme  # noqa: E402
theme.apply(qa, "dark")
w = A.MainWindow()
w.resize(1600, 950)
w.show()
w.tasks.run = lambda title, fn, done, err=None: done(fn(), 0.0)
QMessageBox.warning = staticmethod(lambda *a, **k: LOG.append(a[2]) or QMessageBox.Ok)
QMessageBox.information = staticmethod(lambda *a, **k: LOG.append(a[2]) or QMessageBox.Ok)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)


def pump(n=6):
    for _ in range(n):
        qa.processEvents()


def to_pil(img: QImage, width=WIDTH) -> Image.Image:
    img = img.convertToFormat(QImage.Format_RGBA8888)
    b = bytes(img.constBits())[: img.sizeInBytes()]
    pil = Image.frombuffer("RGBA", (img.width(), img.height()), b, "raw", "RGBA", img.bytesPerLine(), 1).convert("RGB")
    if pil.width > width:
        pil = pil.resize((width, round(pil.height * width / pil.width)), Image.LANCZOS)
    return pil


def shot(widget, name, width=WIDTH):
    pump()
    w.viewport.render()
    pump()
    pil = to_pil(widget.grab().toImage(), width)
    pil.save(OUT / f"{name}.webp", quality=86, method=6)
    if name == "atlas_accueil":
        pil.save(OUT / f"{name}.png", optimize=True)
    LOG.append(f"{name} {pil.size}")
    return pil


def tab(name):
    w.ribbon.setCurrentIndex(TABS[name])
    pump()


def view(azimuth=0.0, elevation=0.0, zoom=1.0, iso=True):
    vp = w.viewport
    if iso:
        vp.view_isometric()
    vp.reset_camera()
    vp.camera.Azimuth(azimuth)
    vp.camera.Elevation(elevation)
    vp.camera.Zoom(zoom)
    vp.render()
    pump()


def clear():
    w.doc.clear()
    w.doc.sketchesChanged.emit()
    w.viewport.clear_overlay()
    pump()


# ------------------------------------------------------------------ pièces synthétiques
def organic() -> Mesh:
    """Forme organique allongée (aucun scan) : ellipsoïde effilé, quelques reliefs doux."""
    s = pv.ParametricEllipsoid(42, 38, 115, u_res=120, v_res=90, w_res=1).triangulate().clean()
    P = np.asarray(s.points, float)
    z = P[:, 2]
    t = (z + 115) / 230
    k = 0.78 + 0.32 * t
    k += 0.05 * np.sin(z / 18.0) * np.cos(np.arctan2(P[:, 1], P[:, 0]) * 2)
    P[:, 0] *= k
    P[:, 1] *= k
    P[:, 0] += 6 * np.sin(z / 60.0)
    s.points = P
    s = s.subdivide(1).clean()
    F = s.faces.reshape(-1, 4)[:, 1:]
    V = np.asarray(s.points, float)
    if np.einsum("ij,ij->i", V[F[:, 0]], np.cross(V[F[:, 1]], V[F[:, 2]])).sum() < 0:
        F = F[:, [0, 2, 1]]                          # normales vers l'extérieur
    return Mesh(V, F)


def ring_on(mesh: Mesh, z0, wave=4.0, n=10):
    v = mesh.vertices
    band = v[np.abs(v[:, 2] - z0) < 3]
    c = band[:, :2].mean(axis=0)
    r = np.linalg.norm(band[:, :2] - c, axis=1).mean()
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.stack([c[0] + r * np.cos(t), c[1] + r * np.sin(t), z0 + wave * np.sin(2 * t)], 1)


def cad_part():
    """Support avec 4 lamages M6, une patte et deux congés (arbre CAO complet)."""
    w.doc.params = [dict(name="L", expr="80", comment="longueur"), dict(name="e", expr="20", comment="épaisseur")]
    base = SketchObject("Base", preset_plane("XY (dessus)", 0.0))
    m = base.model
    p = [m.add_point(q) for q in [(0, 0), (80, 0), (80, 50), (0, 50)]]
    ls = [m.add_line(p[i], p[(i + 1) % 4]) for i in range(4)]
    m.add_con("fix", [p[0]], at=[0.0, 0.0])
    for i, c in enumerate(("horizontal", "vertical", "horizontal", "vertical")):
        m.add_con(c, [ls[i]["id"]])
    m.add_con("length", [ls[0]["id"]], 80.0)
    m.cons[-1]["expr"] = "L"
    m.add_con("length", [ls[1]["id"]], 50.0)
    m.add_circle(m.add_point((40, 25)), 8)
    m.solve()
    top = SketchObject("Trous", preset_plane("XY (dessus)", 20.0))
    for q in [(12, 12), (68, 12), (12, 38), (68, 38)]:
        top.model.add_ent("point", p=top.model.add_point(q))
    lug = SketchObject("Patte", preset_plane("XZ (face)", 0.0))
    a = [lug.model.add_point(q) for q in [(28, 20), (52, 20), (52, 42), (28, 42)]]
    for i in range(4):
        lug.model.add_line(a[i], a[(i + 1) % 4])
    sks = [base, top, lug]
    for sk in sks:
        w.doc.sketches.append(sk)
    w.doc.sketchesChanged.emit()
    F = CS.new_feature
    cad = dict(base=None, features=[
        F("extrude", "Semelle", base.uid, dict(distance=20), "new"),
        F("hole", "Lamages M6", top.uid, dict(type="Lamage", diameter=6.6, through=True, cb_d=11, cb_depth=6.4), "cut"),
        F("extrude", "Patte", lug.uid, dict(distance=50, direction="Sens opposé"), "add"),
        F("fillet", "Congés", None, dict(radius=6, edges=[[0, 0, 10], [80, 0, 10]]), "add")])
    cad["features"][0]["exprs"] = {"distance": "e"}
    shape, st = CS.rebuild(cad, {s.uid: s for s in sks}, values=w.doc.param_values())
    cad["states"] = st
    obj = SceneObject("Support", CS.mesh_of(shape), source_brep=shape)
    obj.cad = cad
    obj.material = "Aluminium 6061"
    w.doc.add(obj)
    w.doc.set_active(obj)
    return obj, base


def run():
    vp = w.viewport
    # ============================== 1. forme organique : accueil, zone entre deux courbes, épaissir
    org = SceneObject("Forme", organic())
    org.curves = [Curve("Bord bas", ring_on(org.mesh, -55), True), Curve("Bord haut", ring_on(org.mesh, 30), True)]
    w.doc.add(org)
    w.doc.set_active(org)
    tab("Accueil")
    view(30, 10, 1.15)
    shot(w, "atlas_accueil")

    tab("Courbes")
    w.pick_zone_between_curves()
    pump()
    v = org.world_mesh().vertices
    target = v[np.argmin(np.abs(v[:, 2] + 12) + np.abs(v[:, 1]) * 0.2 - v[:, 0] * 0.01)]
    vp.pointPicked.emit(org, -1, target)
    pump()
    shot(w, "zone_entre_courbes")
    frames_zone = [to_pil(vp.grab().toImage(), 900)]
    w._region_pick_finish(True)
    pump()
    frames_zone.append(to_pil(vp.grab().toImage(), 900))

    tab("Modifier")
    op = REGISTRY["thicken"]
    res = op.func(org.world_mesh(), selection=org.selection, thickness=6.0, direction=op.params[1].choices[0])
    w.doc.apply_result(org, res, "épaissi", True)
    pump()
    thick = w.doc.active
    thick.color = "#E8A25C"
    org.visible = False
    w.doc.notify(org)
    w.doc.notify(thick)
    view(30, 10, 1.15)
    shot(w, "epaissir_zone")
    frames_zone.append(to_pil(vp.grab().toImage(), 900))
    for _ in range(2):
        frames_zone.append(frames_zone[-1])
    frames_zone[0].save(OUT / "anim_zone_epaissir.webp", save_all=True, append_images=frames_zone[1:],
                        duration=[1400, 1200, 1600, 800, 800], loop=0, quality=80)

    # comparaison : copie déformée contrôlée face à l'original
    from atlas_fab.core.compare import compare
    from atlas_fab.ui.compare_dialog import CompareResult
    for o in list(w.doc.objects):
        o.visible = o is org
        w.doc.notify(o)
    m2 = org.mesh.copy()
    V = m2.vertices.copy()
    bump = np.exp(-((V[:, 2] - 20) ** 2 + (V[:, 1] - 15) ** 2) / 600.0) * 1.6
    V += (V - np.r_[V[:, :2].mean(0), 0] * [1, 1, 0]) * 0 + np.c_[bump, bump * 0, bump * 0]
    V[:, 2] += 0.3
    m2 = Mesh(V, m2.faces)
    chk = SceneObject("Pièce contrôlée", m2)
    w.doc.add(chk)
    w.doc.set_active(chk)
    org.visible = False
    w.doc.notify(org)
    c = compare(chk.world_mesh(), org.world_mesh(), 0.5)
    lim = max(1.5, float(np.percentile(np.abs(c.d_face), 99)))
    vp.show_compare_map(chk, c.d_face, 0.5, lim)
    dlg = CompareResult(w, chk, org, c, lim)
    dlg.show()
    tab("Analyse")
    view(-60, 10, 1.15)
    shot(w, "comparaison_fenetre")
    shot(dlg, "comparaison_rapport", 900)
    dlg.close()
    vp.clear_overlay()

    # orthoprothèse : assistant + rectification
    w.doc.set_active(org)
    org.visible = True
    w.doc.notify(org)
    tab("Orthoprothèse")
    w.open_wizard()
    pump()
    shot(w._wizard, "assistant_orthoprothese", 900)
    w._wizard.close()

    # ============================== 2. pièce CAO
    clear()
    obj, base = cad_part()
    tab("CAO")
    w.cad_dock.show()
    w.cad_dock.raise_()
    view(-35, 15, 1.2)
    shot(w, "cao_piece")
    turn = []
    for k in range(24):
        vp.camera.Azimuth(15)
        vp.render()
        pump(2)
        turn.append(to_pil(vp.grab().toImage(), 720))
    turn[0].save(OUT / "anim_cao_rotation.webp", save_all=True, append_images=turn[1:], duration=110, loop=0,
                 quality=78)

    w.edit_sketch(base)
    pump()
    ed = w.sketch_editor
    QTimer.singleShot(0, ed.canvas.fit)
    pump(10)
    shot(ed, "esquisse")
    ed.finished.emit(True)
    pump()

    from atlas_fab.ui.cad_tools import DrawingDialog, MassDialog
    md = MassDialog(w, obj)
    md.resize(620, 560)
    shot(md, "proprietes_masse", 800)
    md.done(0)
    dd = DrawingDialog(w, obj)
    dd.resize(1300, 820)
    dd.show()
    pump()
    dd.rebuild()
    pump()
    shot(dd, "mise_en_plan", 1400)
    dd.close()

    from atlas_fab.ui.cad_features import VariablesDialog
    try:
        vd = VariablesDialog(w)
        vd.resize(640, 360)
        vd.show()
        pump()
        shot(vd, "variables", 800)
        vd.close()
    except Exception:  # noqa: BLE001
        LOG.append("variables : " + traceback.format_exc(limit=1))

    # impression
    tab("Impression")
    w.run_print_prep()
    pump(10)
    pd = w._print_dlg
    for b in pd.findChildren(QPushButton):
        if "rient" in b.text() or "nalys" in b.text():
            b.click()
            pump(10)
            break
    from PySide6.QtWidgets import QCheckBox
    for c in pd.findChildren(QCheckBox):
        if "surplomb" in c.text():
            c.setChecked(True)
            pump(10)
    shot(w, "impression")
    shot(pd, "impression_reglages", 700)
    pd.close()
    vp.clear_overlay()

    # ============================== 3. assemblage
    clear()
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    plate = BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 60, 40, 10).Shape(),
                            BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20, 20, -1), gp_Dir(0, 0, 1)), 4, 12).Shape()).Shape()
    pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), 4, 30).Shape()
    Aobj = SceneObject("Plaque", CS.mesh_of(plate), source_brep=plate)
    Bobj = SceneObject("Pion", CS.mesh_of(pin), source_brep=pin, color="#E8A25C")
    w.doc.add(Aobj)
    w.doc.add(Bobj)
    Bobj.translation = np.array([70.0, 50.0, 30.0])
    w.doc.notify(Bobj)
    w.doc.set_active(Aobj)
    tab("CAO")
    view(-30, 20, 1.0)
    before = to_pil(vp.grab().toImage(), 900)
    dlg = w.open_assembly()
    pump()

    def bw(q):
        M = Bobj.matrix()
        return M[:3, :3] @ np.asarray(q, float) + M[:3, 3]
    dlg.picked(dict(obj=Aobj, cell=-1, point=np.array([24.0, 20.0, 5.0]), normal=None))
    dlg.picked(dict(obj=Bobj, cell=-1, point=bw([15, 0, 4.0]), normal=None))
    dlg.add()
    dlg.picked(dict(obj=Aobj, cell=-1, point=np.array([50.0, 35.0, 10.0]), normal=None))
    dlg.picked(dict(obj=Bobj, cell=-1, point=bw([0, 0, 0]), normal=None))
    dlg.typ.setCurrentIndex(dlg.typ.findData("aligner"))
    dlg.off.setValue(25)
    dlg.add()
    view(-30, 20, 1.0)
    after = to_pil(vp.grab().toImage(), 900)
    shot(w, "assemblage")
    shot(dlg, "assemblage_contraintes", 600)
    before.save(OUT / "anim_assemblage.webp", save_all=True, append_images=[after], duration=[1300, 1800], loop=0,
                quality=80)
    dlg.close()


def finish(code):
    s = QSettings("Atlas", "Atlas")
    for k, v in _saved.items():
        if v is None:
            s.remove(k)
        else:
            s.setValue(k, v)
    for f in w.recovery.dir.glob(f"*{os.getpid()}*"):
        f.unlink()
    print("\n".join(str(x) for x in LOG), flush=True)
    os._exit(code)


def main():
    try:
        run()
        finish(0)
    except Exception:  # noqa: BLE001
        LOG.append(traceback.format_exc())
        finish(1)


QTimer.singleShot(600, main)
qa.exec()
