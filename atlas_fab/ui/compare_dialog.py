"""Analyse › Comparer à une référence : carte d'écarts colorée, statistiques, et rapport PDF (contrôle qualité).

Le rapport tient sur une page A4 : identification, verdict, trois vues de la carte d'écarts, légende,
statistiques et histogramme des écarts (part de surface par classe)."""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

import numpy as np
from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QVBoxLayout)

from ..core.compare import Comparison, colour
from .icons import icon


def _pct(x: float) -> str:
    return f"{100 * x:.1f} %".replace(".", ",")


def _mm(x: float, sign=True) -> str:
    return (f"{x:+.3f}" if sign else f"{x:.3f}").replace(".", ",") + " mm"


def stats_rows(c: Comparison) -> list[tuple[str, str]]:
    s = c.stats
    return [
        ("Tolérance", f"± {_mm(c.tol, False)}"),
        ("Surface dans la tolérance", _pct(s["inside"])),
        ("Surface en trop (> +tol.)", _pct(s["above"])),
        ("Surface manquante (< −tol.)", _pct(s["below"])),
        ("Écart mini / maxi", f"{_mm(s['min'])} / {_mm(s['max'])}"),
        ("Écart moyen ± écart type", f"{_mm(s['mean'])} ± {_mm(s['std'], False)}"),
        ("Écart quadratique (RMS)", _mm(s["rms"], False)),
        ("90 % de la surface entre", f"{_mm(s['p05'])} et {_mm(s['p95'])}"),
        ("Plus grand écart (Hausdorff)", _mm(s["hausdorff"], False)),
        ("Référence non couverte, maxi", _mm(s["ref_uncovered"], False)),
        ("Points mesurés", f"{s['n_points']:,}".replace(",", " ")),
    ]


class CompareSetup(QDialog):
    def __init__(self, win, target, others):
        super().__init__(win)
        self.setWindowTitle("Comparer à une référence")
        f = QFormLayout(self)
        f.addRow(QLabel(f"<b>Pièce contrôlée :</b> {target.name}"))
        self.ref = QComboBox()
        for o in others:
            self.ref.addItem(o.name, o.id)
        f.addRow("Référence", self.ref)
        self.tol = QDoubleSpinBox()
        self.tol.setRange(0.001, 100)
        self.tol.setDecimals(3)
        self.tol.setSingleStep(0.05)
        self.tol.setSuffix(" mm")
        self.tol.setValue(float(win.settings.value("compare/tol", 0.2)))
        f.addRow("Tolérance ±", self.tol)
        h = QLabel("Les deux objets doivent être superposés (Modifier › Aligner). Vert : dans la tolérance · "
                   "jaune → rouge : matière en trop · cyan → bleu : matière manquante.")
        h.setWordWrap(True)
        h.setStyleSheet("color: #aaa;")
        f.addRow(h)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Comparer")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


class CompareResult(QDialog):
    def __init__(self, win, target, reference, c: Comparison, lim: float):
        super().__init__(win)
        self.win, self.target, self.reference, self.c, self.lim = win, target, reference, c, lim
        self.setWindowTitle(f"Comparaison · {target.name}")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        ok = c.stats["conform"]
        verdict = QLabel(("<span style='color:#8fd18f'>● Conforme</span> : tous les points sont dans ± "
                          f"{_mm(c.tol, False)}") if ok else
                         ("<span style='color:#ff9a6b'>● Hors tolérance</span> : "
                          f"{_pct(1 - c.stats['inside'])} de la surface hors de ± {_mm(c.tol, False)}"))
        verdict.setStyleSheet("font-size: 11pt;")
        lay.addWidget(verdict)
        form = QFormLayout()
        for k, v in stats_rows(c):
            lbl = QLabel(v)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow(k, lbl)
        lay.addLayout(form)
        row = QHBoxLayout()
        b = QPushButton(icon("export_step"), "Exporter le rapport PDF…")
        b.clicked.connect(self.export_pdf)
        row.addWidget(b)
        row.addStretch(1)
        close = QPushButton("Fermer")
        close.clicked.connect(self.close)
        row.addWidget(close)
        lay.addLayout(row)

    # ------------------------------------------------------------ rapport
    def _views(self) -> list[tuple[str, QImage]]:
        """Trois vues de la carte d'écarts, seule la pièce contrôlée visible ; la vue est remise en place."""
        vp = self.win.viewport
        cam = vp.camera_position
        hidden = []
        legend = getattr(vp, "_overlays", {}).get("legend", [])
        for a in legend:                      # le rapport a sa propre légende
            if a.GetVisibility():
                a.SetVisibility(False)
                hidden.append(a)
        decor = vp.decorations_hidden()          # cube de vue, grille, plateau : pas dans le rapport
        decor.__enter__()
        for oid, actor in vp.obj_actors.items():
            if oid != self.target.id and actor.GetVisibility():
                actor.SetVisibility(False)
                hidden.append(actor)
        out = []
        try:
            for title, view in (("Vue isométrique", "isometric"), ("Dessus", "xy"), ("Face", "xz")):
                vp.set_view(view)
                vp.render()
                img = np.ascontiguousarray(vp.screenshot(return_img=True)[:, :, :3])
                q = QImage(img.data, img.shape[1], img.shape[0], 3 * img.shape[1], QImage.Format_RGB888).copy()
                out.append((title, q))
        finally:
            for a in hidden:
                a.SetVisibility(True)
            decor.__exit__(None, None, None)
            vp.camera_position = cam
            vp.render()
        return out

    def export_pdf(self):
        start = str(Path(self.win.settings.value("last_dir", str(Path.home()))) /
                    f"Rapport {self.target.name}.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Rapport de comparaison", start, "PDF (*.pdf)")
        if not path:
            return
        from ..core import dims as D
        rows = D.rows([self.target])
        write_pdf(path, self.c, self.target.name, self.reference.name, self._views(), self.lim, rows)
        self.win.statusBar().showMessage(f"Rapport enregistré : {path}", 15000)
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def write_pdf(path: str, c: Comparison, name: str, ref_name: str, views, lim: float, dims=None):
    """dims : lignes (objet, cote, type, valeur, unité, détail) des cotes gardées, ajoutées en page 2."""
    pdf = QPdfWriter(path)
    pdf.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(14, 14, 14, 14),
                                  QPageLayout.Millimeter))
    pdf.setResolution(150)
    pdf.setTitle(f"Rapport de comparaison — {name}")
    pdf.setCreator("Atlas-Fab")
    p = QPainter(pdf)
    W = pdf.width()
    mm = pdf.resolution() / 25.4
    violet = QColor("#7768D0")

    def font(pt, bold=False):
        f = QFont("Segoe UI", pt)
        f.setBold(bold)
        p.setFont(f)

    y = 0.0
    font(18, True)
    p.setPen(violet)
    p.drawText(QRectF(0, y, W, 12 * mm), Qt.AlignLeft | Qt.AlignVCenter, "Rapport de comparaison")
    font(9)
    p.setPen(QColor("#555"))
    p.drawText(QRectF(0, y, W, 12 * mm), Qt.AlignRight | Qt.AlignVCenter,
               f"Atlas-Fab · {_dt.datetime.now():%d/%m/%Y %H:%M}")
    y += 13 * mm
    p.setPen(QPen(violet, 0.6 * mm))
    p.drawLine(QPointF(0, y), QPointF(W, y))
    y += 4 * mm
    font(10)
    p.setPen(Qt.black)
    p.drawText(QRectF(0, y, W, 6 * mm), Qt.AlignLeft, f"Pièce contrôlée : {name}")
    y += 6 * mm
    p.drawText(QRectF(0, y, W, 6 * mm), Qt.AlignLeft, f"Référence : {ref_name}")
    y += 8 * mm
    ok = c.stats["conform"]
    font(13, True)
    p.setPen(QColor("#2e8b3e") if ok else QColor("#c0392b"))
    p.drawText(QRectF(0, y, W, 8 * mm), Qt.AlignLeft,
               f"Conforme : tous les points dans ± {_mm(c.tol, False)}" if ok else
               f"Hors tolérance : {_pct(1 - c.stats['inside'])} de la surface hors de ± {_mm(c.tol, False)}")
    y += 11 * mm

    # vues : la première en grand, les deux autres en dessous
    if views:
        big_h = 78 * mm
        img = views[0][1]
        r = _fit(img, QRectF(0, y, W * 0.80, big_h))
        p.drawImage(r, img)
        _legend(p, QRectF(W * 0.83, y + 4 * mm, W * 0.17, big_h - 8 * mm), c.tol, lim, mm, font)
        y += big_h + 2 * mm
        small_h = 48 * mm
        for i, (title, im) in enumerate(views[1:3]):
            box = QRectF(i * W / 2, y, W / 2 - 2 * mm, small_h)
            p.drawImage(_fit(im, box), im)
            font(8)
            p.setPen(QColor("#555"))
            p.drawText(QRectF(box.x(), y + small_h, box.width(), 5 * mm), Qt.AlignCenter, title)
        y += small_h + 8 * mm

    # statistiques (gauche) + histogramme (droite)
    font(9)
    p.setPen(Qt.black)
    rows = stats_rows(c)
    rh = 5.2 * mm
    for i, (k, v) in enumerate(rows):
        if i % 2 == 0:
            p.fillRect(QRectF(0, y + i * rh, W * 0.48, rh), QColor("#f1effb"))
        p.drawText(QRectF(1.5 * mm, y + i * rh, W * 0.28, rh), Qt.AlignVCenter | Qt.AlignLeft, k)
        p.drawText(QRectF(W * 0.16, y + i * rh, W * 0.32 - 1.5 * mm, rh), Qt.AlignVCenter | Qt.AlignRight, v)
    _histogram(p, QRectF(W * 0.53, y, W * 0.47, len(rows) * rh), c, lim, mm, font)
    if dims:
        pdf.newPage()
        y = 0.0
        font(14, True)
        p.setPen(violet)
        p.drawText(QRectF(0, y, W, 10 * mm), Qt.AlignLeft | Qt.AlignVCenter, "Cotes")
        y += 11 * mm
        cols = [(0.0, 0.22, "Cote"), (0.22, 0.18, "Type"), (0.40, 0.18, "Valeur"), (0.58, 0.42, "Détail")]
        font(9, True)
        p.setPen(Qt.black)
        for x0, w0, t in cols:
            p.drawText(QRectF(W * x0 + 1.5 * mm, y, W * w0, rh), Qt.AlignVCenter | Qt.AlignLeft, t)
        y += rh
        font(9)
        for i, (_o, n, k, v, u, det) in enumerate(dims):
            if y + rh > pdf.height():
                pdf.newPage()
                y = 0.0
            if i % 2 == 0:
                p.fillRect(QRectF(0, y, W, rh), QColor("#f1effb"))
            val = (f"{v:.3f} {u}" if u == "mm" else f"{v:.2f} {u}").replace(".", ",")
            for (x0, w0, _t), text in zip(cols, (n, k, val, det)):
                p.drawText(QRectF(W * x0 + 1.5 * mm, y, W * w0 - 2 * mm, rh), Qt.AlignVCenter | Qt.AlignLeft, text)
            y += rh
    p.end()


def _fit(img: QImage, box: QRectF) -> QRectF:
    s = min(box.width() / img.width(), box.height() / img.height())
    w, h = img.width() * s, img.height() * s
    return QRectF(box.x() + (box.width() - w) / 2, box.y() + (box.height() - h) / 2, w, h)


def _legend(p, r: QRectF, tol, lim, mm, font):
    bar = QRectF(r.x(), r.y(), 6 * mm, r.height())
    n = 120
    for i in range(n):
        v = lim - 2 * lim * (i + 0.5) / n
        p.fillRect(QRectF(bar.x(), bar.y() + i * bar.height() / n, bar.width(), bar.height() / n + 1),
                   QColor.fromRgbF(*colour(v, tol, lim)))
    p.setPen(QColor("#333"))
    p.drawRect(bar)
    font(7)
    for v in (lim, tol, 0.0, -tol, -lim):
        yy = bar.y() + (lim - v) / (2 * lim) * bar.height()
        p.drawLine(QPointF(bar.right(), yy), QPointF(bar.right() + 1.5 * mm, yy))
        p.drawText(QRectF(bar.right() + 2 * mm, yy - 3 * mm, r.width(), 6 * mm), Qt.AlignVCenter | Qt.AlignLeft,
                   _mm(v) if v else "0")
    p.drawText(QRectF(r.x() - 2 * mm, r.y() - 5 * mm, r.width(), 5 * mm), Qt.AlignLeft, "Écart (mm)")


def _histogram(p, r: QRectF, c: Comparison, lim, mm, font):
    edges, h = c.hist
    font(8)
    p.setPen(Qt.black)
    p.drawText(QRectF(r.x(), r.y(), r.width(), 5 * mm), Qt.AlignLeft, "Répartition des écarts (part de surface)")
    plot = QRectF(r.x(), r.y() + 6 * mm, r.width(), r.height() - 12 * mm)
    top = max(float(h.max()), 1e-9)
    bw = plot.width() / len(h)
    for i, v in enumerate(h):
        mid = 0.5 * (edges[i] + edges[i + 1])
        bh = plot.height() * v / top
        p.fillRect(QRectF(plot.x() + i * bw + 0.3, plot.bottom() - bh, bw - 0.6, bh),
                   QColor.fromRgbF(*colour(mid, c.tol, lim)))
    p.setPen(QColor("#333"))
    p.drawLine(QPointF(plot.x(), plot.bottom()), QPointF(plot.right(), plot.bottom()))
    font(7)
    for v in (-lim, -c.tol, 0, c.tol, lim):
        x = plot.x() + (v + lim) / (2 * lim) * plot.width()
        p.drawLine(QPointF(x, plot.bottom()), QPointF(x, plot.bottom() + 1.2 * mm))
        p.drawText(QRectF(x - 10 * mm, plot.bottom() + 1.3 * mm, 20 * mm, 4 * mm), Qt.AlignCenter,
                   f"{v:+.2f}".replace(".", ",") if v else "0")
