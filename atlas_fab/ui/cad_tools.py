"""Fenêtres « autour de la pièce » (lot 7C) : propriétés de masse, mise en plan PDF / DXF, assemblage simple
(contraintes, nomenclature, export STEP de l'ensemble)."""
from __future__ import annotations

import csv

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import massprops as MP

OTHER = "Autre (masse volumique)…"


def material_combo(current: str | None):
    """Liste des matières + spin de masse volumique pour « Autre »."""
    name, rho = MP.material_of(type("o", (), {"material": current})())
    cb = QComboBox()
    cb.addItems([f"{n}" for n in MP.MATERIALS] + [OTHER])
    sp = QDoubleSpinBox()
    sp.setRange(0.001, 30.0)
    sp.setDecimals(3)
    sp.setSuffix(" g/cm³")
    sp.setValue(rho)
    if name in MP.MATERIALS:
        cb.setCurrentText(name)
        sp.setEnabled(False)
    else:
        cb.setCurrentText(OTHER)

    def changed(t):
        sp.setEnabled(t == OTHER)
        if t in MP.MATERIALS:
            sp.blockSignals(True)
            sp.setValue(MP.MATERIALS[t])
            sp.blockSignals(False)
    cb.currentTextChanged.connect(changed)
    return cb, sp


def material_value(cb, sp) -> str:
    t = cb.currentText()
    return t if t in MP.MATERIALS else f"Perso|{sp.value():.4f}"


def _visible_parts(doc):
    return [o for o in doc.objects if o.visible]


# ====================================================================== masse
class MassDialog(QDialog):
    def __init__(self, win, obj):
        super().__init__(win)
        self.win, self.obj = win, obj
        self.setWindowTitle(f"Propriétés de masse — {obj.name}")
        self.resize(620, 560)
        lay = QVBoxLayout(self)
        top = QFormLayout()
        row = QHBoxLayout()
        self.mat, self.rho = material_combo(obj.material)
        row.addWidget(self.mat, 1)
        row.addWidget(self.rho)
        top.addRow("Matière de la pièce :", row)
        self.all = QCheckBox("Ensemble des pièces visibles (chacune avec sa matière)")
        top.addRow("", self.all)
        lay.addLayout(top)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Grandeur", "Valeur"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.table, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: #9aa;")
        lay.addWidget(self.note)
        bb = QHBoxLayout()
        self.show_cog = QCheckBox("Montrer le centre de gravité")
        self.show_cog.setChecked(True)
        bb.addWidget(self.show_cog)
        bb.addStretch(1)
        for text, slot in [("Copier", self.copy), ("Exporter CSV…", self.export_csv), ("Fermer", self.accept)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            bb.addWidget(b)
        lay.addLayout(bb)
        self.mat.currentTextChanged.connect(self.compute)
        self.rho.valueChanged.connect(self.compute)
        self.all.toggled.connect(self.compute)
        self.show_cog.toggled.connect(self.compute)
        self.rows, self.props = [], None
        self.compute()

    def compute(self):
        new = material_value(self.mat, self.rho)
        if new != (self.obj.material or MP.DEFAULT_MATERIAL):
            self.obj.material = new
            self.win.doc.set_modified(True)
        try:
            if self.all.isChecked():
                parts = _visible_parts(self.win.doc)
                props = [MP.of_object(o, MP.material_of(o)[1]) for o in parts]
                self.props = MP.combine(props)
                name = f"Ensemble ({len(parts)} pièces)"
                mat = ""
            else:
                mat, rho = MP.material_of(self.obj)
                self.props = MP.of_object(self.obj, rho)
                name = self.obj.name
                mat = "Autre" if mat == "Perso" else mat
            self.rows = MP.report(name, self.props, mat)
            self.note.setText("" if self.props.exact else
                              "Calcul sur le maillage : le résultat n'est juste que si la pièce est fermée "
                              "(étanche). Pièce CAO ou STEP : calcul exact sur le solide.")
        except Exception as exc:  # noqa: BLE001
            self.rows, self.props = [("Erreur", str(exc))], None
        self.table.setRowCount(len(self.rows))
        for i, (k, v) in enumerate(self.rows):
            self.table.setItem(i, 0, QTableWidgetItem(k))
            it = QTableWidgetItem(v)
            if k == "Masse":
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            self.table.setItem(i, 1, it)
        self.draw_cog()

    def draw_cog(self):
        vp = self.win.viewport
        if not self.show_cog.isChecked() or self.props is None:
            vp.clear_overlay("mass_cog")
            return
        import pyvista as pv
        c = self.props.center
        wm = self.obj.world_mesh()
        r = max(float(np.linalg.norm(np.ptp(wm.vertices, axis=0))) * 0.012, 0.3)
        actors = [vp._m_add(pv.Sphere(radius=r, center=c), color="#ff3d7f")]
        _w, ax = self.props.principal
        for i, col in enumerate(("#ff5050", "#50d050", "#5080ff")):
            a = ax[:, i] * r * 6
            actors.append(vp._m_add(pv.Line(c - a, c + a), color=col, line_width=3))
        vp.set_overlay("mass_cog", actors)

    def copy(self):
        QGuiApplication.clipboard().setText("\n".join(f"{k}\t{v}" for k, v in self.rows))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exporter", f"{self.obj.name}_masse.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                csv.writer(fh, delimiter=";").writerows(self.rows)

    def done(self, r):
        self.win.viewport.clear_overlay("mass_cog")
        super().done(r)


# ====================================================================== mise en plan
class DrawingDialog(QDialog):
    def __init__(self, win, obj):
        from ..core import drawing as D
        super().__init__(win)
        self.D = D
        self.win, self.obj = win, obj
        self.setWindowTitle(f"Mise en plan — {obj.name}")
        self.resize(1180, 760)
        root = QHBoxLayout(self)
        left = QWidget()
        left.setFixedWidth(300)
        f = QFormLayout(left)
        self.fmt = QComboBox()
        self.fmt.addItems(list(D.SHEETS))
        self.fmt.setCurrentText("A3 paysage")
        f.addRow("Format :", self.fmt)
        self.scale = QComboBox()
        self.scale.addItems(["Automatique"] + [D.scale_label(s) for s in D.SCALES])
        f.addRow("Échelle :", self.scale)
        g = QGroupBox("Vues (projection européenne)")
        gl = QVBoxLayout(g)
        self.vchk = {}
        for k in ("face", "dessus", "gauche", "iso"):
            c = QCheckBox(D.VIEW_NAMES[k])
            c.setChecked(True)
            c.setEnabled(k != "face")
            gl.addWidget(c)
            self.vchk[k] = c
        f.addRow(g)
        self.hidden = QCheckBox("Lignes cachées (interrompues)")
        self.hidden.setChecked(True)
        self.dims = QCheckBox("Cotes d'encombrement")
        self.dims.setChecked(True)
        self.holes = QCheckBox("Perçages et rayons (Ø, R, axes)")
        self.holes.setChecked(True)
        for c in (self.hidden, self.dims, self.holes):
            f.addRow(c)
        self.title = QLineEdit(obj.name)
        f.addRow("Titre :", self.title)
        self.author = QLineEdit(win.settings.value("drawing/author", "", str))
        f.addRow("Dessiné par :", self.author)
        mat, rho = MP.material_of(obj)
        try:
            self.mass = MP.of_object(obj, rho).mass
        except Exception:  # noqa: BLE001
            self.mass = None
        self.mat_label = "Autre" if mat == "Perso" else mat
        f.addRow("Matière :", QLabel(f"{self.mat_label}" + (f" · {self.mass:.1f} g".replace(".", ",")
                                                           if self.mass is not None else "")))
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color: #9aa;")
        f.addRow(self.info)
        bb = QVBoxLayout()
        for text, slot in [("Exporter en PDF…", self.export_pdf), ("Exporter en DXF…", self.export_dxf),
                           ("Fermer", self.accept)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            bb.addWidget(b)
        f.addRow(bb)
        root.addWidget(left)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background: #50555c;")
        self.preview.setMinimumSize(640, 460)
        root.addWidget(self.preview, 1)
        self._views, self._hidden_done = {}, None
        for w in (self.fmt, self.scale):
            w.currentIndexChanged.connect(self.rebuild)
        for c in list(self.vchk.values()) + [self.hidden, self.dims, self.holes]:
            c.toggled.connect(self.rebuild)
        self.title.textChanged.connect(self.rebuild)
        self.author.textChanged.connect(self.rebuild)
        self.sheet = None
        QTimer.singleShot(0, self.rebuild)

    def views(self):
        keys = [k for k, c in self.vchk.items() if c.isChecked()]
        hid = self.hidden.isChecked()
        if self._hidden_done != hid:
            self._views, self._hidden_done = {}, hid
        need = [k for k in keys if k not in self._views]
        if need:
            QGuiApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self._views.update(self.D.views_of(self.obj, need, hid))
            finally:
                QGuiApplication.restoreOverrideCursor()
        return {k: self._views[k] for k in keys}

    def rebuild(self):
        D = self.D
        sc = None if self.scale.currentIndex() == 0 else D.SCALES[self.scale.currentIndex() - 1]
        try:
            self.sheet, s, notes = D.build_sheet(
                self.obj, self.views(), self.fmt.currentText(), sc, self.title.text(), self.author.text(),
                self.mat_label, self.mass, self.dims.isChecked(), self.holes.isChecked())
        except Exception as exc:  # noqa: BLE001
            self.sheet = None
            self.info.setText(f"Mise en plan impossible : {exc}")
            return
        exact = self.obj.source_brep is not None
        self.info.setText(f"Échelle {D.scale_label(s)}. " + (
            "Arêtes exactes du solide." if exact else
            "Pièce maillée : seules les silhouettes sont tracées (pas de lignes cachées).")
            + ("\n⚠ " + " ; ".join(notes) if notes else ""))
        self._show()

    def _show(self):
        if self.sheet is None:
            return
        w = max(self.preview.width() - 16, 300)
        h = max(self.preview.height() - 16, 200)
        k = min(w / self.sheet.w, h / self.sheet.h)
        img = self.D.render_image(self.sheet, int(self.sheet.w * k))
        self.preview.setPixmap(QPixmap.fromImage(img))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._show)

    def export_pdf(self, path=None):
        if self.sheet is None:
            return
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Mise en plan", f"{self.title.text() or self.obj.name}.pdf",
                                                  "PDF (*.pdf)")
            if not path:
                return
        self.win.settings.setValue("drawing/author", self.author.text())
        self.D.write_pdf(self.sheet, path, self.title.text())
        self.win.statusBar().showMessage(f"Mise en plan enregistrée : {path}", 6000)
        return path

    def export_dxf(self, path=None):
        from ..core import dxf as X
        if self.sheet is None:
            return
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Mise en plan", f"{self.title.text() or self.obj.name}.dxf",
                                                  "Dessin DXF (*.dxf)")
            if not path:
                return
        X.write(path, self.D.dxf_items(self.sheet), layers=("0", "CACHEES", "COTES", "AXES", "CADRE"))
        self.win.statusBar().showMessage(f"Mise en plan DXF enregistrée : {path}", 6000)
        return path


# ====================================================================== assemblage
class AssemblyDialog(QDialog):
    """Fenêtre non modale : on clique les faces dans la vue 3D pendant qu'elle est ouverte."""

    def __init__(self, win):
        from ..core import assembly as AS
        super().__init__(win)
        self.AS = AS
        self.win = win
        self.setWindowTitle("Assemblage")
        self.setModal(False)
        self.resize(430, 560)
        lay = QVBoxLayout(self)
        help_ = QLabel("Chaque contrainte relie une face de la pièce <b>fixe</b> (cliquée en premier) à une face de "
                       "la pièce <b>à déplacer</b>. Faces planes pour « Plaquer » / « Aligner », faces "
                       "cylindriques (trou, arbre) pour « Axes confondus ».")
        help_.setWordWrap(True)
        lay.addWidget(help_)
        f = QFormLayout()
        self.typ = QComboBox()
        for k, v in AS.TYPES.items():
            self.typ.addItem(v, k)
        f.addRow("Contrainte :", self.typ)
        self.off = QDoubleSpinBox()
        self.off.setRange(-1e5, 1e5)
        self.off.setDecimals(3)
        self.off.setSuffix(" mm")
        f.addRow("Décalage :", self.off)
        self.flip = QCheckBox("Inverser le sens")
        f.addRow("", self.flip)
        lay.addLayout(f)
        self.step = QLabel()
        self.step.setWordWrap(True)
        self.step.setStyleSheet("padding: 6px; background: #3d3670; color: white; border-radius: 4px;")
        lay.addWidget(self.step)
        sel_btn = QPushButton("Prendre la face peinte (pinceau) de l'objet actif")
        sel_btn.setToolTip("Peignez la face avec le Pinceau ou la Zone lisse (la fenêtre reste ouverte), puis cliquez "
                           "ici : son plan moyen sert de face, comme un clic")
        sel_btn.clicked.connect(self.pick_selection)
        lay.addWidget(sel_btn)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Ajouter la contrainte")
        self.add_btn.clicked.connect(self.add)
        restart = QPushButton("Recommencer")
        restart.clicked.connect(self.reset_pick)
        row.addWidget(self.add_btn)
        row.addWidget(restart)
        lay.addLayout(row)
        lay.addWidget(QLabel("<b>Contraintes</b>"))
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        for text, slot in [("Supprimer", self.remove), ("Recaler tout", self.resolve)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)
        row = QHBoxLayout()
        for text, slot in [("Nomenclature…", lambda: BomDialog(self.win).exec()),
                           ("Exporter en STEP…", self.export_step), ("Fermer", self.close)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)
        win.set_tool("nav")
        win.viewport.facePicked.connect(self.picked)
        self.reset_pick()
        self.refresh()

    # ------------------------------------------------------------ choix des faces
    def reset_pick(self):
        self.a = self.b = None
        self.win.viewport.clear_overlay("asm_pick")
        self._update_step()

    def _update_step(self):
        if self.a is None:
            t = ("1 · Cliquez une face de la pièce FIXE (outil Navigation, Échap), ou peignez-la au pinceau puis "
                 "« Prendre la face peinte ».")
        elif self.b is None:
            t = f"2 · Fixe : {self._name(self.a)} — {self.AS.describe_ref(self.a)}. " \
                "Cliquez une face de la pièce À DÉPLACER."
        else:
            t = f"Fixe : {self._name(self.a)} ({self.AS.describe_ref(self.a)}) · à déplacer : " \
                f"{self._name(self.b)} ({self.AS.describe_ref(self.b)}). Cliquez « Ajouter »."
        self.step.setText(t)
        self.add_btn.setEnabled(self.a is not None and self.b is not None)

    def _name(self, ref):
        o = self.win.doc.get(ref["obj"])
        return f"« {o.name} »" if o else "?"

    def pick_selection(self):
        obj = self.win.doc.active
        if obj is None or obj.selection is None or not obj.selection.any():
            self.step.setText("Rien de peint sur l'objet actif : outil Pinceau (B) ou Zone lisse (R), peignez la face, "
                              "puis recliquez ce bouton. La fenêtre peut rester ouverte.")
            return
        try:
            ref = self.AS.ref_from_faces(obj, np.nonzero(obj.selection)[0])
        except Exception as exc:  # noqa: BLE001
            self.step.setText(f"Face illisible : {exc}")
            return
        self._use_ref(ref)

    def picked(self, pick):
        if not pick or not self.isVisible():
            return
        obj = pick["obj"]
        try:
            ref = self.AS.ref_from_pick(obj, np.asarray(pick["point"], float), pick.get("cell"))
        except Exception as exc:  # noqa: BLE001
            self.step.setText(f"Face illisible : {exc}")
            return
        self._use_ref(ref)

    def _use_ref(self, ref):
        if self.a is None or self.b is not None:
            self.a, self.b = ref, None
        elif ref["obj"] == self.a["obj"]:
            self.a = ref                      # même pièce : on remplace la face fixe
        else:
            self.b = ref
            want = "axe" if ref["kind"] == "axis" and self.a["kind"] == "axis" else None
            if want:
                self.typ.setCurrentIndex(self.typ.findData("axe"))
            elif self.typ.currentData() == "axe":
                self.typ.setCurrentIndex(self.typ.findData("plaquer"))
        self._draw_pick()
        self._update_step()

    def _draw_pick(self):
        lines = []
        for ref, in [(r,) for r in (self.a, self.b) if r is not None]:
            o = self.win.doc.get(ref["obj"])
            if o is None:
                continue
            w = self.AS.world_ref(o, ref)
            size = max(float(np.linalg.norm(np.ptp(o.world_mesh().vertices, axis=0))) * 0.08, 2.0)
            if w["kind"] == "axis":
                lines.append(np.array([w["p"] - w["d"] * size * 3, w["p"] + w["d"] * size * 3]))
            else:
                n = w["n"]
                u = np.cross(n, [1, 0, 0] if abs(n[0]) < 0.9 else [0, 1, 0])
                u /= np.linalg.norm(u)
                v = np.cross(n, u)
                sq = [w["p"] + size * (a * u + b * v) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]
                lines.append(np.array(sq))
                lines.append(np.array([w["p"], w["p"] + n * size * 1.5]))
        self.win.viewport.draw_lines("asm_pick", lines, "#ff3d7f", 4)

    # ------------------------------------------------------------ contraintes
    def add(self):
        if self.a is None or self.b is None:
            return
        m = self.AS.new_mate(self.typ.currentData(), self.a, self.b, self.off.value(), self.flip.isChecked())
        try:
            A, B = self.win.doc.get(m["a"]["obj"]), self.win.doc.get(m["b"]["obj"])
            self.AS.mate_motion(m, A, B)
        except ValueError as exc:
            QMessageBox.warning(self, "Assemblage", str(exc))
            return
        self.win.doc.mates.append(m)
        self.win.doc.set_modified(True)
        self.resolve()
        self.reset_pick()

    def resolve(self):
        """Recale toutes les pièces contraintes (une seule étape d'annulation par pièce déplacée)."""
        doc = self.win.doc
        before = {o.id: (o.translation.copy(), o.rotation.copy()) for o in doc.objects}
        errors = self.AS.solve(doc, doc.mates)
        for o in doc.objects:
            t0, r0 = before[o.id]
            if not (np.allclose(t0, o.translation, atol=1e-9) and np.allclose(r0, o.rotation, atol=1e-12)):
                t1, r1 = o.translation.copy(), o.rotation.copy()
                o.translation, o.rotation = t0, r0
                doc.push_transform_undo(o, f"Assemblage · {o.name}")
                o.translation, o.rotation = t1, r1
                doc.notify(o)
        self.refresh(errors)
        self.win.viewport.render()
        return errors

    def remove(self):
        it = self.list.currentItem()
        if it is None:
            return
        mid = it.data(Qt.UserRole)
        self.win.doc.mates = [m for m in self.win.doc.mates if m["id"] != mid]
        self.win.doc.set_modified(True)
        self.refresh()

    def refresh(self, errors=None):
        bad = {id(m): msg for m, msg in (errors or []) if m is not None}
        self.list.clear()
        for m in self.win.doc.mates:
            txt = f"{self.AS.TYPES[m['type']].split(' (')[0]} : {self._name(m['a'])} ← {self._name(m['b'])}"
            if m.get("offset"):
                txt += f" · {m['offset']:g} mm".replace(".", ",")
            if id(m) in bad:
                txt = "⚠ " + txt + f" — {bad[id(m)]}"
            it = QListWidgetItem(txt)
            it.setData(Qt.UserRole, m["id"])
            self.list.addItem(it)
        glob = [msg for m, msg in (errors or []) if m is None]
        if glob:
            self.step.setText("⚠ " + glob[0])

    def export_step(self, path=None):
        parts = _visible_parts(self.win.doc)
        if not parts:
            return
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Exporter l'assemblage", "assemblage.step",
                                                  "STEP (*.step *.stp)")
            if not path:
                return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            notes = self.AS.export_step(path, parts)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Assemblage", f"Export impossible : {exc}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.win.statusBar().showMessage(f"Assemblage exporté ({len(parts)} pièces) : {path}"
                                         + (" — " + " ; ".join(notes) if notes else ""), 8000)
        return path

    def closeEvent(self, e):
        try:
            self.win.viewport.facePicked.disconnect(self.picked)
        except (RuntimeError, TypeError):
            pass
        self.win.viewport.clear_overlay("asm_pick")
        self.win._asm_dlg = None
        super().closeEvent(e)

    def reject(self):
        self.close()


class BomDialog(QDialog):
    HEAD = ["Rep.", "Désignation", "Qté", "Matière", "Masse unit. (g)", "Masse tot. (g)"]

    def __init__(self, win):
        from ..core import assembly as AS
        super().__init__(win)
        self.setWindowTitle("Nomenclature (pièces visibles)")
        self.resize(640, 380)
        lay = QVBoxLayout(self)
        self.rows = AS.bom(_visible_parts(win.doc))
        t = QTableWidget(len(self.rows) + 1, len(self.HEAD))
        t.setHorizontalHeaderLabels(self.HEAD)
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        tot_q = tot_m = 0
        for i, r in enumerate(self.rows):
            vals = [str(r[0]), r[1], str(r[2]), r[3], f"{r[4]:.2f}".replace(".", ","),
                    f"{r[5]:.2f}".replace(".", ",")]
            tot_q += r[2]
            tot_m += r[5]
            for j, v in enumerate(vals):
                t.setItem(i, j, QTableWidgetItem(v))
        last = len(self.rows)
        t.setItem(last, 1, QTableWidgetItem("Total"))
        t.setItem(last, 2, QTableWidgetItem(str(tot_q)))
        t.setItem(last, 5, QTableWidgetItem(f"{tot_m:.2f}".replace(".", ",")))
        lay.addWidget(t)
        bb = QDialogButtonBox()
        exp = bb.addButton("Exporter CSV…", QDialogButtonBox.ActionRole)
        exp.clicked.connect(self.export_csv)
        bb.addButton(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def export_csv(self, path=None):
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Nomenclature", "nomenclature.csv", "CSV (*.csv)")
            if not path:
                return
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(self.HEAD)
            for r in self.rows:
                w.writerow([r[0], r[1], r[2], r[3], f"{r[4]:.2f}".replace(".", ","), f"{r[5]:.2f}".replace(".", ",")])
        return path
