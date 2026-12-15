"""Alignement interactif (outil « Aligner ») : tout se choisit graphiquement dans la vue 3D.

L'objet actif au lancement est l'objet DÉPLACÉ. On clique directement dans la vue :
  - Trous / cylindres : clic sur la paroi d'un trou (ou d'un pion) de l'objet déplacé, puis de la cible ;
    l'axe trouvé s'affiche aussitôt (anneau + axe).
  - Points : clic sur l'objet déplacé (D1, D2…) et sur la cible (C1, C2…) ; Dn ira sur Cn.
  - Surfaces (ICP) : clic sur la cible ; recalage fin de toute la surface.
Un clic sur un autre objet en fait la cible. Rien n'est demandé à l'avance (ni sélection, ni courbe).
"""
from __future__ import annotations

import numpy as np
import pyvista as pv
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from ..core import align
from ..core import selection as sel
from .align_dialog import METHODS, _holes, _points

MOVING_COLOR, TARGET_COLOR = "#FFB020", "#35D0FF"


class AlignPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.moving = None
        self.target = None
        self.picks = {"moving": [], "target": []}     # points : (objet, point local) · trous : dict cylindre
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.head = QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        f = QFormLayout()
        self.method = QComboBox()
        self.method.addItems(METHODS)
        self.method.currentIndexChanged.connect(lambda *_: self.clear())
        f.addRow("Méthode", self.method)
        self.flip = QCheckBox("Inverser le sens des axes (face à face)")
        f.addRow("", self.flip)
        self.prealign = QCheckBox("Pré-alignement global (objets éloignés / tournés)")
        f.addRow("", self.prealign)
        self.iterations = QSpinBox()
        self.iterations.setRange(5, 500)
        self.iterations.setValue(60)
        f.addRow("Itérations ICP", self.iterations)
        lay.addLayout(f)
        self.help = QLabel()
        self.help.setWordWrap(True)
        self.help.setStyleSheet("color: #aaa;")
        lay.addWidget(self.help)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.RichText)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Annuler le dernier clic")
        b.clicked.connect(self.undo_pick)
        row.addWidget(b)
        b = QPushButton("Tout effacer")
        b.clicked.connect(self.clear)
        row.addWidget(b)
        lay.addLayout(row)
        self.go = QPushButton("Aligner")
        self.go.setStyleSheet("font-weight: bold;")
        self.go.clicked.connect(self.run)
        lay.addWidget(self.go)
        lay.addStretch(1)
        win.viewport.alignPicked.connect(self.on_pick)
        win.doc.objectRemoved.connect(lambda *_: self.start())

    # ------------------------------------------------------------ état
    def start(self):
        """Appelé quand l'outil est activé : l'objet actif devient l'objet déplacé."""
        self.moving = self.win.doc.active
        others = [o for o in self.win.doc.objects if o is not self.moving and o.visible]
        if self.target not in others:
            self.target = others[0] if len(others) == 1 else None
        self.clear()

    def clear(self):
        self.picks = {"moving": [], "target": []}
        self._refresh()

    def undo_pick(self):
        for side in ("target", "moving"):
            if self.picks[side] and (side == "moving" or len(self.picks["target"]) >= len(self.picks["moving"])):
                self.picks[side].pop()
                break
        self._refresh()

    def on_pick(self, obj, cell, point):
        if self.moving is None or obj is None or cell < 0:
            return
        side = "moving" if obj is self.moving else "target"
        if side == "target":
            if obj is not self.target:
                self.target = obj
                self.picks["target"] = []
        m = self.method.currentIndex()
        if m == 0:
            wm = obj.world_mesh()
            region = sel.smooth_region(wm, sel.face_normals(wm), cell, self.win.viewport.region_angle)
            try:
                cyl = align.fit_cylinder(wm, region)
            except Exception as exc:  # noqa: BLE001
                self.status.setText(f"<span style='color:#ff8080'>Pas de cylindre ici : {exc}</span>")
                return
            cyl["hole"] = bool(cyl.get("hole", False))
            self.picks[side].append(cyl)
        elif m == 1:
            mat = obj.matrix()
            local = np.linalg.solve(mat[:3, :3], point - mat[:3, 3])
            self.picks[side].append((obj, local))
        self._refresh()

    def _world_points(self, side):
        out = []
        for obj, local in self.picks[side]:
            mat = obj.matrix()
            out.append(mat[:3, :3] @ local + mat[:3, 3])
        return np.array(out).reshape(-1, 3)

    # ------------------------------------------------------------ affichage
    def _refresh(self):
        m = self.method.currentIndex()
        self.flip.setVisible(m == 0)
        self.prealign.setVisible(m == 2)
        self.iterations.setVisible(m == 2)
        mv = self.moving.name if self.moving else "—"
        tg = self.target.name if self.target else "cliquez sur l'objet cible"
        self.head.setText(f"<b>Objet déplacé</b> <span style='color:{MOVING_COLOR}'>■</span> {mv}<br>"
                          f"<b>Cible</b> <span style='color:{TARGET_COLOR}'>■</span> {tg}")
        self.help.setText([
            "Cliquez la paroi d'un trou / pion sur l'objet déplacé, puis la paroi correspondante sur la cible "
            "(même ordre). 1 paire : axes confondus · 2 paires ou plus : position + rotation.",
            "Cliquez des points sur l'objet déplacé (D1, D2…) puis les points correspondants sur la cible "
            "(C1, C2…), dans le même ordre. 1 paire : translation · 2 : + direction · 3 ou plus : complet.",
            "Cliquez la cible. Recalage fin de toute la surface (pièces qui se superposent : scan / modèle…)."][m])
        a, b = self.picks["moving"], self.picks["target"]
        if m == 0:
            def desc(cs):
                return ", ".join(f"{'trou' if c['hole'] else 'cyl.'} Ø{2 * c['radius']:.2f}" for c in cs) or "—"
            self.status.setText(f"Déplacé : {desc(a)}<br>Cible : {desc(b)}")
            ok = bool(a) and bool(b) and self.target is not None
        elif m == 1:
            n = min(len(a), len(b))
            self.status.setText(f"{len(a)} point(s) sur l'objet déplacé · {len(b)} sur la cible → <b>{n} paire(s)</b>")
            ok = n >= 1 and self.target is not None
        else:
            self.status.setText("")
            ok = self.target is not None and self.moving is not None
        self.go.setEnabled(bool(ok) and self.moving is not None and self.target is not self.moving)
        self._draw()

    def _draw(self):
        vp = self.win.viewport
        actors = []
        m = self.method.currentIndex()
        for side, color, tag in (("moving", MOVING_COLOR, "D"), ("target", TARGET_COLOR, "C")):
            if m == 1:
                pts = self._world_points(side)
                if len(pts):
                    actors.append(vp._m_add(pv.PolyData(pts), color=color, point_size=16,
                                            render_points_as_spheres=True))
                    actors.append(vp.add_point_labels(pts, [f"{tag}{i + 1}" for i in range(len(pts))], font_size=15,
                                                      text_color=color, shape_opacity=0.0, show_points=False,
                                                      always_visible=True, reset_camera=False, pickable=False))
            elif m == 0:
                for i, c in enumerate(self.picks[side]):
                    ax, ctr, r = np.asarray(c["axis"]), np.asarray(c["center"]), c["radius"]
                    u = np.cross(ax, [1, 0, 0]) if abs(ax[0]) < 0.9 else np.cross(ax, [0, 1, 0])
                    u /= np.linalg.norm(u)
                    v = np.cross(ax, u)
                    t = np.linspace(0, 2 * np.pi, 73)
                    ring = ctr + r * (np.outer(np.cos(t), u) + np.outer(np.sin(t), v))
                    half = max(c.get("height", r) / 2, r) * 1.4
                    actors.append(vp._m_add(pv.lines_from_points(ring), color=color, line_width=4))
                    actors.append(vp._m_add(pv.lines_from_points(np.array([ctr - ax * half, ctr + ax * half])),
                                            color=color, line_width=2))
                    actors.append(vp.add_point_labels(ctr[None], [f"{tag}{i + 1}"], font_size=15, text_color=color,
                                                      shape_opacity=0.0, show_points=False, always_visible=True,
                                                      reset_camera=False, pickable=False))
        vp.set_overlay("align", actors)

    # ------------------------------------------------------------ calcul
    def run(self):
        win, moving, target = self.win, self.moving, self.target
        if moving is None or target is None:
            return
        m = self.method.currentIndex()
        if m == 0:
            a, b, flip = list(self.picks["moving"]), list(self.picks["target"]), self.flip.isChecked()
            fn = lambda: _holes(a, b, flip)  # noqa: E731
        elif m == 1:
            a, b = self._world_points("moving"), self._world_points("target")
            fn = lambda: _points(a, b)  # noqa: E731
        else:
            src, dst = moving.world_mesh(), target.world_mesh()
            pre, it = self.prealign.isChecked(), self.iterations.value()

            def fn():
                mat, rms, near = align.global_align(src, dst, it) if pre else align.icp(src, dst, it)
                return mat, f"écart moyen {rms:.4f} mm · {near:.0f} % de la surface en contact"

        def done(result, seconds):
            mat, text = result
            if moving not in win.doc.objects:
                return
            win.doc.push_transform_undo(moving)
            moving.apply_world(mat)
            win.doc.notify(moving)
            if m == 0:          # les axes mémorisés sont en coordonnées monde : on les recalcule au besoin
                self.picks["moving"] = []
            self._refresh()
            win.statusBar().showMessage(f"Aligné {moving.name} sur {target.name} : {text} · {seconds:.2f} s")
            self.status.setText(self.status.text() + f"<br><b style='color:#7CF29A'>✔ {text}</b>")

        win.tasks.run("Alignement en cours…", fn, done, win._error)

    def leave(self):
        self.win.viewport.clear_overlay("align")
