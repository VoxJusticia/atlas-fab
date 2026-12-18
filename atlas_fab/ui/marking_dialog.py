"""Dialogue de marquage : image PNG ou texte, aperçu, paramètres de gravure / embossage."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QFont, QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QRadioButton,
                               QVBoxLayout, QWidget)

from ..ops.marking import TREATMENTS, crop, load_rgb, text_image, treat_image

_last: dict = {}


def _spin(lo, hi, val, step, suffix, dec=2):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class MarkingDialog(QDialog):
    PICK = 2      # code de retour : l'utilisateur veut cliquer le point sur la pièce
    REGIONS = 3   # code de retour : l'utilisateur veut cliquer les régions entre les courbes 3D

    def __init__(self, target_name: str, ctx=None, parent=None):
        """ctx : contexte de l'appli (zones, placement, aperçu 3D) ; une simple chaîne = texte de placement fixe."""
        super().__init__(parent)
        self.setWindowTitle("Marquage")
        self.setMinimumWidth(480)
        self.settings = QSettings("Atlas", "Atlas")
        self.image: np.ndarray | None = None
        self.ctx = None if isinstance(ctx, str) or ctx is None else ctx
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<b>Objet :</b> {target_name}"))
        from .icons import icon

        # ------------------------------------------------ zone et disposition
        zf = QFormLayout()
        zrow = QHBoxLayout()
        self.zone = QComboBox()
        for key, label in (self.ctx.zones if self.ctx else [("point", "Point visé")]):
            self.zone.addItem(label, key)
            if key == "nocurve":                     # simple explication : visible, pas choisissable
                self.zone.model().item(self.zone.count() - 1).setEnabled(False)
        if self.ctx:
            self.zone.setCurrentIndex(max(0, self.zone.findData(self.ctx.default())))
        self.zone.setToolTip("Où marquer :\n· autour d'un point : toute la surface sous l'image ;\n"
                             "· faces sélectionnées : le marquage s'arrête au bord de la sélection ;\n"
                             "· intérieur d'une courbe 3D fermée : découpe exacte sur la courbe ;\n"
                             "· régions entre les courbes 3D : toutes les courbes découpent la pièce, vous cliquez "
                             "la ou les régions voulues.")
        zrow.addWidget(self.zone, 1)
        pick = QPushButton(icon("pick_point"), "Choisir le point…")
        pick.setToolTip("Ferme cette fenêtre le temps de cliquer l'endroit à marquer sur la pièce (clic gauche ; "
                        "Échap annule). Le marquage y est centré, perpendiculaire à la surface ; vos réglages "
                        "sont gardés.")
        pick.clicked.connect(self._pick)
        zrow.addWidget(pick)
        self.reg_btn = QPushButton(icon("curve_select_zone"), "Choisir les régions…")
        self.reg_btn.setToolTip("Toutes les courbes 3D découpent la pièce en régions (anneaux, bandes, morceaux "
                                "entre courbes qui se croisent). Cliquez la région à marquer ; Ctrl/Maj+clic en "
                                "ajoute ou retire une, Alt+clic retire ; Entrée valide, Échap revient ici.")
        self.reg_btn.clicked.connect(self._regions)
        self.reg_btn.setVisible(self.zone.findData("regions") >= 0)
        zrow.addWidget(self.reg_btn)
        zf.addRow("Zone", zrow)
        drow = QHBoxLayout()
        self.layout_mode = QComboBox()
        self.layout_mode.addItems(["Une fois, au centre de la zone", "Répété pour remplir la zone"])
        self.layout_mode.setToolTip("Répété : le motif est pavé (avec l'espacement) sur toute la zone choisie.")
        self.gap = _spin(0, 1000, 2, 0.5, " mm")
        self.gap.setToolTip("Espacement entre deux répétitions du motif.")
        self.gap_lbl = QLabel("espacement")
        drow.addWidget(self.layout_mode, 1)
        drow.addWidget(self.gap_lbl)
        drow.addWidget(self.gap)
        zf.addRow("Disposition", drow)
        lay.addLayout(zf)
        self.place_lbl = QLabel(ctx if isinstance(ctx, str) else "")
        self.place_lbl.setWordWrap(True)
        self.place_lbl.setStyleSheet("color: #8fb3ff;")
        lay.addWidget(self.place_lbl)
        self.show3d = QCheckBox("Aperçu sur la pièce (vue 3D) : contours en bleu, cadre de l'image en orange")
        self.show3d.setChecked(self.ctx is not None)
        self.show3d.setVisible(self.ctx is not None)
        lay.addWidget(self.show3d)
        from PySide6.QtCore import QTimer
        self._pv_timer = QTimer(self)
        self._pv_timer.setSingleShot(True)
        self._pv_timer.setInterval(200)
        self._pv_timer.timeout.connect(self._update_3d)

        # ------------------------------------------------ source
        src = QHBoxLayout()
        self.r_img, self.r_txt = QRadioButton("Image (PNG, JPG…)"), QRadioButton("Texte")
        self.r_pat = QRadioButton("Motif (trous, nid d'abeille…)")
        grp = QButtonGroup(self)
        grp.addButton(self.r_img)
        grp.addButton(self.r_txt)
        grp.addButton(self.r_pat)
        src.addWidget(self.r_img)
        src.addWidget(self.r_txt)
        src.addWidget(self.r_pat)
        lay.addLayout(src)

        self.img_box = QWidget()
        il = QHBoxLayout(self.img_box)
        il.setContentsMargins(0, 0, 0, 0)
        self.path = QLineEdit()
        self.path.setPlaceholderText("Blanc = intact · noir = profondeur max · transparent = intact")
        browse = QPushButton("Parcourir…")
        browse.clicked.connect(self._browse)
        il.addWidget(self.path)
        il.addWidget(browse)
        self.path.editingFinished.connect(self._update_image)
        lay.addWidget(self.img_box)

        self.treat_box = QWidget()
        trl = QFormLayout(self.treat_box)
        trl.setContentsMargins(0, 0, 0, 0)
        self.treatment = QComboBox()
        self.treatment.addItems(TREATMENTS)
        self.treatment.setToolTip("Une image couleur est toujours convertie en niveaux de gris.\n"
                                  "Contraste auto : le plus sombre devient noir (profondeur max), le plus clair blanc.\n"
                                  "Bords détectés : seuls les contours de l'image sont gardés, en traits noirs sur blanc "
                                  "(gravure à profondeur constante, idéal pour une photo ou un logo en couleur).")
        self.line = _spin(0.05, 20, 0.6, 0.1, " mm", 2)
        self.line.setToolTip("Épaisseur des traits gravés, sur la pièce.")
        self.sens = _spin(0.0, 1.0, 0.5, 0.1, "", 2)
        self.sens.setToolTip("Plus haut = plus de bords (détails faibles, texture) ; plus bas = seulement les "
                             "contours francs.")
        self.line_lbl, self.sens_lbl = QLabel("Épaisseur des traits"), QLabel("Sensibilité")
        trl.addRow("Traitement", self.treatment)
        trl.addRow(self.line_lbl, self.line)
        trl.addRow(self.sens_lbl, self.sens)
        self.treatment.currentIndexChanged.connect(self._update_image)
        self.line.valueChanged.connect(self._update_image)
        self.sens.valueChanged.connect(self._update_image)
        lay.addWidget(self.treat_box)
        self._raw: tuple[str, np.ndarray] | None = None

        self.txt_box = QWidget()
        tl = QFormLayout(self.txt_box)
        tl.setContentsMargins(0, 0, 0, 0)
        self.text = QPlainTextEdit()
        self.text.setMaximumHeight(60)
        self.text.textChanged.connect(self._update_image)
        self.font = QFontComboBox()
        self.font.setCurrentFont(QFont("Arial"))
        self.font.currentFontChanged.connect(self._update_image)
        self.bold = QCheckBox("Gras")
        self.bold.setChecked(True)
        self.bold.toggled.connect(self._update_image)
        fr = QHBoxLayout()
        fr.addWidget(self.font, 1)
        fr.addWidget(self.bold)
        tl.addRow("Texte", self.text)
        tl.addRow("Police", fr)
        lay.addWidget(self.txt_box)

        from ..ops.patterns import PATTERNS, SIZE_LABEL
        self._size_label = SIZE_LABEL
        self.pat_box = QWidget()
        pf = QFormLayout(self.pat_box)
        pf.setContentsMargins(0, 0, 0, 0)
        self.pattern = QComboBox()
        self.pattern.addItems(PATTERNS)
        self.pat_size = _spin(0.05, 1000, 4.0, 0.5, " mm", 2)
        self.pat_space = _spin(0.0, 1000, 1.5, 0.25, " mm", 2)
        self.pat_space.setToolTip("Matière laissée entre deux trous voisins (épaisseur du mur).")
        self.pat_len = _spin(0.1, 1000, 10.0, 1.0, " mm", 2)
        self.pat_size_lbl, self.pat_len_lbl = QLabel("Diamètre"), QLabel("Longueur")
        pf.addRow("Motif", self.pattern)
        pf.addRow(self.pat_size_lbl, self.pat_size)
        pf.addRow("Espacement (mur)", self.pat_space)
        pf.addRow(self.pat_len_lbl, self.pat_len)
        for sig in (self.pattern.currentIndexChanged, self.pat_size.valueChanged, self.pat_space.valueChanged,
                    self.pat_len.valueChanged):
            sig.connect(self._update_image)
        lay.addWidget(self.pat_box)

        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(110)
        self.preview.setStyleSheet("background: #ffffff; border: 1px solid #555;")
        lay.addWidget(self.preview)
        self.size_lbl = QLabel()
        self.size_lbl.setStyleSheet("color: #aaa;")
        lay.addWidget(self.size_lbl)

        # ------------------------------------------------ paramètres
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItems(["Graver", "Embosser", "Percer (traversant)"])
        self.mode.setToolTip("Percer : les zones plus sombres que le seuil traversent la pièce (booléen exact).")
        self.threshold = _spin(0.01, 0.99, 0.5, 0.05, "", 2)
        self.threshold.setToolTip("Gris en dessous duquel la zone est percée (0 = noir, 1 = blanc).")
        self.depth = _spin(0.01, 100, 0.5, 0.1, " mm")
        self.width = _spin(0.5, 5000, 30, 1, " mm", 3)
        self.width.valueChanged.connect(self._width_changed)
        self.rotation = _spin(-360, 360, 0, 15, " °", 1)
        off = QHBoxLayout()
        self.off_x = _spin(-5000, 5000, 0, 1, " mm", 2)
        self.off_y = _spin(-5000, 5000, 0, 1, " mm", 2)
        off.addWidget(QLabel("→"))
        off.addWidget(self.off_x)
        off.addWidget(QLabel("↑"))
        off.addWidget(self.off_y)
        self.invert = QCheckBox("Inverser (clair = creux)")
        self.resolution = _spin(0.02, 10, 0.2, 0.05, " mm", 3)
        self.resolution.setToolTip("Taille des triangles dans la zone marquée. Plus petit = plus net, plus lourd.\n"
                                   "Le résultat est ensuite simplifié automatiquement.")
        form.addRow("Mode", self.mode)
        self.depth_lbl = QLabel("Profondeur / hauteur")
        form.addRow(self.depth_lbl, self.depth)
        self.thr_lbl = QLabel("Seuil (zones percées)")
        form.addRow(self.thr_lbl, self.threshold)
        self.width_lbl = QLabel("Largeur de l'image")
        form.addRow(self.width_lbl, self.width)
        form.addRow("Rotation", self.rotation)
        form.addRow("Décalage", off)
        form.addRow("", self.invert)
        form.addRow("Finesse", self.resolution)
        lay.addLayout(form)

        self.new_object = QCheckBox("Créer un nouvel objet (garder l'original)")
        lay.addWidget(self.new_object)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Appliquer")
        buttons.button(QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        lay.addWidget(buttons)

        self.r_img.toggled.connect(self._source_changed)
        self.r_pat.toggled.connect(self._source_changed)
        self.layout_mode.currentIndexChanged.connect(lambda *_: self.r_pat.isChecked() and self._update_image())
        self.mode.currentTextChanged.connect(self._mode_changed)
        self._restore()
        self._source_changed()
        self._mode_changed()
        for sig in (self.zone.currentIndexChanged, self.layout_mode.currentIndexChanged, self.gap.valueChanged,
                    self.width.valueChanged, self.rotation.valueChanged, self.off_x.valueChanged,
                    self.off_y.valueChanged, self.invert.toggled, self.threshold.valueChanged,
                    self.mode.currentIndexChanged, self.show3d.toggled):
            sig.connect(self._schedule_3d)
        self.zone.currentIndexChanged.connect(self._zone_changed)
        self._zone_changed()
        self._ready = True

    # ------------------------------------------------------------------ état
    def _restore(self):
        d = _last
        self._restoring = True
        {"text": self.r_txt, "image": self.r_img, "pattern": self.r_pat}.get(d.get("source", "text"),
                                                                          self.r_txt).setChecked(True)
        self.pattern.setCurrentText(d.get("pattern", self.pattern.itemText(0)))
        for key, wdg in (("pat_size", self.pat_size), ("pat_space", self.pat_space), ("pat_len", self.pat_len)):
            if key in d:
                wdg.setValue(d[key])
        self.text.setPlainText(d.get("text", "ATLAS"))
        self.path.setText(d.get("path", ""))
        if "font" in d:
            self.font.setCurrentFont(QFont(d["font"]))
        self.bold.setChecked(d.get("bold", True))
        self.treatment.setCurrentText(d.get("treatment", TREATMENTS[0]))
        self.line.setValue(d.get("line", 0.6))
        self.sens.setValue(d.get("sensitivity", 0.5))
        self.mode.setCurrentText(d.get("mode", "Graver"))
        for key in ("depth", "width", "rotation", "gap", "resolution", "threshold"):
            if key in d:
                getattr(self, key).setValue(d[key])
        self.invert.setChecked(d.get("invert", False))
        self.layout_mode.setCurrentIndex(1 if d.get("repeat", False) else 0)
        self._restoring = False
        self.new_object.setChecked(d.get("new_object", False))


    def through(self) -> bool:
        return self.mode.currentText().startswith("Percer")

    def _mode_changed(self, *_):
        t = self.through()
        self.thr_lbl.setVisible(t)
        self.threshold.setVisible(t)
        self.depth_lbl.setText("Profondeur de perçage (0 = toute la pièce)" if t else "Profondeur / hauteur")
        if t:
            self.depth.setMinimum(0.0)
            self.depth.setValue(_last.get("depth_through", 0.0))
        else:
            if self.depth.value() < 0.01:
                self.depth.setValue(_last.get("depth", 0.5))
            self.depth.setMinimum(0.01)
        self.resolution.setToolTip("Tolérance des contours percés." if t else
                                   "Taille des triangles dans la zone marquée. Plus petit = plus net, plus lourd.\n"
                                   "Le résultat est ensuite simplifié automatiquement.")

    def _source_changed(self, *_):
        is_img, is_pat = self.r_img.isChecked(), self.r_pat.isChecked()
        self.img_box.setVisible(is_img)
        self.treat_box.setVisible(is_img)
        self.txt_box.setVisible(not is_img and not is_pat)
        self.pat_box.setVisible(is_pat)
        if is_pat and self.zone.currentData() != "point" and self.layout_mode.currentIndex() == 0 \
                and not getattr(self, "_restoring", False):
            self.layout_mode.setCurrentIndex(1)       # un motif se répète sur la zone, en général
        self._update_image()

    def pattern_repeat(self) -> bool:
        return self.r_pat.isChecked() and self.layout_mode.currentIndex() == 1

    def _browse(self):
        start = self.path.text() or self.settings.value("last_image_dir", str(Path.home()))
        p, _ = QFileDialog.getOpenFileName(self, "Image de marquage", start,
                                           "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if p:
            self.settings.setValue("last_image_dir", str(Path(p).parent))
            self.path.setText(p)
            self._update_image()

    def _update_image(self, *_):
        self.image = None
        try:
            edges = self.treatment.currentText() == TREATMENTS[2]
            for w in (self.line_lbl, self.line, self.sens_lbl, self.sens):
                w.setVisible(edges)
            if self.r_img.isChecked():
                path = self.path.text().strip()
                if path:
                    if self._raw is None or self._raw[0] != path:
                        self._raw = (path, load_rgb(path))
                    self.image = treat_image(self._raw[1], self.treatment.currentText(), self.width.value(),
                                             self.line.value(), self.sens.value())
            elif self.r_pat.isChecked():
                from ..ops.patterns import PATTERNS, pattern_image
                kind = self.pattern.currentText()
                self.pat_size_lbl.setText(self._size_label.get(kind, "Taille"))
                self.pat_len.setVisible(kind == PATTERNS[5])
                self.pat_len_lbl.setVisible(kind == PATTERNS[5])
                rep = self.layout_mode.currentIndex() == 1
                self.width_lbl.setText("Largeur d'une période (auto)" if rep else "Largeur du panneau (carré)")
                self.gap.setVisible(not rep)
                self.gap_lbl.setVisible(not rep)
                if rep:      # une période exacte, répétée sans espacement : motif continu sans couture
                    self.image, w_mm = pattern_image(kind, self.pat_size.value(), self.pat_space.value(),
                                                     self.pat_len.value())
                    self.width.blockSignals(True)
                    self.width.setValue(w_mm)
                    self.width.blockSignals(False)
                    self.width.setEnabled(False)
                else:
                    self.width.setEnabled(True)
                    self.image, _ = pattern_image(kind, self.pat_size.value(), self.pat_space.value(),
                                                  self.pat_len.value(), extent=(self.width.value(), self.width.value()))
            elif self.text.toPlainText().strip():
                self.image = text_image(self.text.toPlainText(), self.font.currentFont().family(),
                                        self.bold.isChecked())
        except Exception as exc:  # noqa: BLE001
            self.preview.setText(str(exc))
            self.image = None
        if not self.r_pat.isChecked():
            self.width.setEnabled(True)
            self.width_lbl.setText("Largeur de l'image")
            self.gap.setVisible(True)
            self.gap_lbl.setVisible(True)
        if self.image is not None:
            a = (np.clip(self.image, 0, 1) * 255).astype(np.uint8)
            h, w = a.shape
            qimg = QImage(a.tobytes(), w, h, w, QImage.Format_Grayscale8)
            self.preview.setPixmap(QPixmap.fromImage(qimg).scaled(420, 110, Qt.KeepAspectRatio,
                                                                  Qt.SmoothTransformation))
        elif not self.preview.text():
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Aucune image")
        self.ok.setEnabled(self.image is not None and self.place_lbl.styleSheet() != "color: #ff8f8f;")
        self._update_size()
        self._schedule_3d()

    def _width_changed(self, *_):
        if (self.r_img.isChecked() and self.treatment.currentText() == TREATMENTS[2]) or self.r_pat.isChecked():
            self._update_image()   # épaisseur des traits en mm -> dépend de la largeur
        else:
            self._update_size()

    def _update_size(self, *_):
        if self.image is None:
            self.size_lbl.setText("")
            return
        h, w = self.image.shape
        self.size_lbl.setText(f"Taille sur la pièce : {self.width.value():.1f} × "
                              f"{self.width.value() * h / w:.1f} mm  ·  image {w} × {h} px")

    # ------------------------------------------------------------------ zone et aperçu 3D
    def _zone_changed(self, *_):
        point = self.zone.currentData() == "point"
        if point and self.layout_mode.currentIndex() == 1:
            self.layout_mode.setCurrentIndex(0)
        self.layout_mode.model().item(1).setEnabled(not point)
        self.layout_mode.setToolTip("Répété : le motif est pavé sur toute la zone choisie."
                                    + ("\n(Choisissez une sélection ou une courbe pour répéter.)" if point else ""))
        rep = self.layout_mode.currentIndex() == 1
        self.gap.setEnabled(rep)
        self.gap_lbl.setEnabled(rep)
        if self.ctx is None:
            return
        if self.zone.currentData() == "regions" and getattr(self, "_ready", False)                 and self.ctx.regions_needed():
            self._regions()            # rien de cliqué encore : on passe directement à la pièce
            return
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                st = self.ctx.state(self.zone.currentData())
            finally:
                QApplication.restoreOverrideCursor()
            self.place_lbl.setText(st["text"])
            self.place_lbl.setStyleSheet("color: #8fb3ff;")
            self.ok.setEnabled(self.image is not None)
        except ValueError as exc:
            self.place_lbl.setText(str(exc))
            self.place_lbl.setStyleSheet("color: #ff8f8f;")
            self.ok.setEnabled(False)

    def _schedule_3d(self, *_):
        rep = self.layout_mode.currentIndex() == 1
        self.gap.setEnabled(rep)
        self.gap_lbl.setEnabled(rep)
        if self.ctx is not None:
            self._pv_timer.start()

    def _update_3d(self):
        if self.ctx is None:
            return
        if not self.show3d.isChecked() or self.image is None:
            self.ctx.clear()
            return
        try:
            self.ctx.preview(self)
        except ValueError:
            self.ctx.clear()

    def _pick(self):
        _last.update(self.values())
        self.done(self.PICK)

    def _regions(self):
        _last.update(self.values())
        self.done(self.REGIONS)

    def _accept(self):
        _last.update(self.values())
        if self.through():
            _last["depth_through"] = self.depth.value()
            _last.pop("depth", None)
        self.accept()

    def values(self) -> dict:
        return dict(
            source="image" if self.r_img.isChecked() else "pattern" if self.r_pat.isChecked() else "text",
            text=self.text.toPlainText(), pattern=self.pattern.currentText(), pat_size=self.pat_size.value(),
            pat_space=self.pat_space.value(), pat_len=self.pat_len.value(),
            path=self.path.text(), treatment=self.treatment.currentText(), line=self.line.value(),
            sensitivity=self.sens.value(), font=self.font.currentFont().family(), bold=self.bold.isChecked(),
            mode=self.mode.currentText(), depth=self.depth.value(), width=self.width.value(),
            rotation=self.rotation.value(), off_x=self.off_x.value(), off_y=self.off_y.value(),
            invert=self.invert.isChecked(), repeat=self.layout_mode.currentIndex() == 1,
            gap=0.0 if self.pattern_repeat() else self.gap.value(),
            zone=self.zone.currentData(),
            resolution=self.resolution.value(), threshold=self.threshold.value(), new_object=self.new_object.isChecked())
