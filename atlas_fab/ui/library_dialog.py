"""Bibliothèque : formes paramétriques (par catégorie) et « Mes modèles ». Choisir à gauche, régler à droite,
« Insérer » ajoute l'objet à la scène (posé sur Z = 0, centré à l'origine)."""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core import library as L
from ..fmt import nb
from .icons import icon


class LibraryDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Bibliothèque de formes et modèles")
        self.resize(720, 480)
        lay = QHBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(240)
        lay.addWidget(self.tree)
        right = QWidget()
        rv = QVBoxLayout(right)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 12pt; font-weight: bold;")
        rv.addWidget(self.title)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setStyleSheet("color: #aaa;")
        rv.addWidget(self.desc)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        rv.addWidget(self.form_host)
        self.info = QLabel()
        self.info.setStyleSheet("color: #b9b0f0;")
        self.info.setWordWrap(True)
        rv.addWidget(self.info)
        rv.addStretch(1)
        row = QHBoxLayout()
        self.del_btn = QPushButton(icon("delete"), "Retirer de mes modèles")
        self.del_btn.clicked.connect(self.delete_model)
        row.addWidget(self.del_btn)
        b = QPushButton(icon("open"), "Dossier")
        b.setToolTip("Ouvrir le dossier « Mes modèles » (STL + fiche) : on peut y déposer des fichiers à la main")
        b.clicked.connect(lambda: os.startfile(str(L.user_dir())) if hasattr(os, "startfile") else None)
        row.addWidget(b)
        b2 = QPushButton(icon("library_add"), "Ajouter l'objet actif")
        b2.setEnabled(win.doc.active is not None)
        b2.clicked.connect(self.add_active)
        row.addWidget(b2)
        row.addStretch(1)
        self.ins_btn = QPushButton(icon("library"), "Insérer")
        self.ins_btn.setDefault(True)
        self.ins_btn.clicked.connect(self.insert)
        row.addWidget(self.ins_btn)
        close = QPushButton("Fermer")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        rv.addLayout(row)
        lay.addWidget(right, 1)
        self.spins: dict[str, QDoubleSpinBox] = {}
        self._values: dict[str, dict] = {}
        self.tree.currentItemChanged.connect(self._select)
        self.tree.itemDoubleClicked.connect(lambda *_: self.insert())
        self.populate()

    # ------------------------------------------------------------ liste
    def populate(self, select=None):
        self.tree.clear()
        first = None
        for cat in L.CATEGORIES:
            top = QTreeWidgetItem([cat])
            top.setFlags(top.flags() & ~Qt.ItemIsSelectable)
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.tree.addTopLevelItem(top)
            if cat == "Mes modèles":
                models = L.user_models()
                for m in models:
                    it = QTreeWidgetItem([m.get("name", "?")])
                    it.setIcon(0, icon("library_add"))
                    it.setData(0, Qt.UserRole, ("user", m))
                    top.addChild(it)
                    if select and m.get("path") == select:
                        first = it
                if not models:
                    it = QTreeWidgetItem(["(vide : « Ajouter l'objet actif »)"])
                    it.setFlags(Qt.NoItemFlags)
                    top.addChild(it)
            else:
                for s in L.SHAPES:
                    if s.category == cat:
                        it = QTreeWidgetItem([s.name])
                        it.setIcon(0, icon(s.icon))
                        it.setData(0, Qt.UserRole, ("shape", s))
                        top.addChild(it)
                        first = first or it
            top.setExpanded(True)
        if first is not None:
            self.tree.setCurrentItem(first)

    def _current(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.UserRole) if it is not None else None

    def _select(self, *_):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.spins.clear()
        data = self._current()
        self.ins_btn.setEnabled(data is not None)
        self.del_btn.setVisible(data is not None and data[0] == "user")
        if data is None:
            self.title.setText("")
            self.desc.setText("")
            self.info.setText("")
            return
        kind, item = data
        if kind == "user":
            self.title.setText(item.get("name", ""))
            sz = item.get("size") or [0, 0, 0]
            self.desc.setText(item.get("note") or f"Enregistré le {item.get('created', '?')}")
            self.info.setText(f"{sz[0]:g} × {sz[1]:g} × {sz[2]:g} mm · {nb(item.get('triangles', 0))} triangles")
            return
        self.title.setText(item.name)
        self.desc.setText(item.description or item.category)
        vals = self._values.setdefault(item.key, {})
        for p in item.params:
            sp = QDoubleSpinBox()
            sp.setRange(p.min, p.max)
            sp.setDecimals(p.decimals)
            sp.setSuffix(p.suffix)
            sp.setValue(vals.get(p.key, p.default))
            sp.valueChanged.connect(lambda v, k=p.key, key=item.key: (self._values[key].__setitem__(k, v),
                                                                       self._update_info()))
            self.form.addRow(p.label, sp)
            self.spins[p.key] = sp
        self._update_info()

    def _update_info(self):
        data = self._current()
        if not data or data[0] != "shape":
            return
        try:
            m = self._build()
        except Exception as exc:  # noqa: BLE001
            self.info.setText(f"Réglages impossibles : {exc}")
            self.ins_btn.setEnabled(False)
            return
        self.ins_btn.setEnabled(True)
        sz = np.ptp(m.vertices, axis=0)
        self.info.setText(f"{sz[0]:.2f} × {sz[1]:.2f} × {sz[2]:.2f} mm · volume {abs(m.volume()) / 1000:.2f} cm³ · "
                          f"{nb(m.n_faces)} triangles")
        self._built = m

    def _build(self):
        _, s = self._current()
        return L.build(s.key, **{k: sp.value() for k, sp in self.spins.items()})

    # ------------------------------------------------------------ actions
    def insert(self):
        data = self._current()
        if data is None:
            return
        kind, item = data
        if kind == "user":
            mesh = L.load_user_model(item)
            obj = self.win.insert_mesh(item.get("name", "Modèle"), mesh, item.get("color"))
        else:
            mesh = self._build()
            obj = self.win.insert_mesh(item.name, mesh)
        if len(self.win.doc.objects) == 1:
            self.win.viewport.reset_camera()
        self.win.statusBar().showMessage(f"Inséré : {obj.name} ({nb(mesh.n_faces)} triangles)", 8000)

    def add_active(self):
        before = {m["path"] for m in L.user_models()}
        self.win.add_to_library()
        new = [m["path"] for m in L.user_models() if m["path"] not in before]
        self.populate(new[0] if new else None)

    def delete_model(self):
        from PySide6.QtWidgets import QMessageBox
        data = self._current()
        if not data or data[0] != "user":
            return
        if QMessageBox.question(self, "Bibliothèque", f"Retirer « {data[1].get('name')} » de vos modèles ? "
                                "Le fichier sera supprimé du dossier de la bibliothèque.") != QMessageBox.Yes:
            return
        L.delete_user_model(data[1])
        self.populate()
