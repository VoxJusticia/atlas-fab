"""Écran de démarrage : logo, nom, barre de chargement.

N'importe que PySide6 : il s'affiche en une fraction de seconde, puis suit le chargement réel des
bibliothèques lourdes (vue 3D, géométrie, GPU) et la création de la fenêtre.
Illustration : resources/splash.png (la pièce dont le maillage se reconstruit) ; l'icône de l'appli
(resources/atlas.png / .ico) est le globe, plus lisible en petit.
"""
from __future__ import annotations

import importlib
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

VIOLET = QColor("#7768D0")
ART = Path(__file__).parent / "resources" / "splash.png"


class Splash(QWidget):
    W, H = 620, 340

    def __init__(self, version: str = ""):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(self.W, self.H)
        self.version = version
        self.value = 0.0
        self.message = "Démarrage…"
        self.art = QPixmap(str(ART)) if ART.exists() else QPixmap()
        scr = QApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - self.W // 2, scr.center().y() - self.H // 2)

    def set_progress(self, value: float, message: str | None = None):
        self.value = max(self.value, min(1.0, value))
        if message:
            self.message = message
        self.repaint()
        QApplication.processEvents()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        card = QPainterPath()
        card.addRoundedRect(r, 14, 14)
        p.fillPath(card, QColor("#1F1D29"))
        p.setPen(QPen(QColor("#3A3650"), 1))
        p.drawPath(card)
        # logo + nom
        if not self.art.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(40, 40, 190, 190), self.art, QRectF(self.art.rect()))
        p.setPen(QColor("#F2F0FA"))
        f = QFont("Segoe UI", 34)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(262, 70, 320, 60), Qt.AlignLeft | Qt.AlignVCenter, "Atlas-Fab")
        p.setPen(QColor("#A6A1BF"))
        p.setFont(QFont("Segoe UI", 12))
        p.drawText(QRectF(264, 130, 320, 28), Qt.AlignLeft | Qt.AlignVCenter, "Modeleur STL · STEP")
        if self.version:
            p.setPen(QColor("#6F6A88"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(QRectF(264, 158, 320, 22), Qt.AlignLeft | Qt.AlignVCenter, f"Version {self.version}")
        # barre de chargement
        x0, y0, bw = 40.0, self.H - 46.0, self.W - 80.0
        p.setPen(QColor("#8A85A3"))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(QRectF(x0, y0 - 26, bw, 20), Qt.AlignLeft | Qt.AlignVCenter, self.message)
        p.drawText(QRectF(x0, y0 - 26, bw, 20), Qt.AlignRight | Qt.AlignVCenter, f"{int(100 * self.value)} %")
        track = QPainterPath()
        track.addRoundedRect(QRectF(x0, y0, bw, 5), 2.5, 2.5)
        p.fillPath(track, QColor("#33304A"))
        if self.value > 0:
            bar = QPainterPath()
            bar.addRoundedRect(QRectF(x0, y0, max(5.0, bw * self.value), 5), 2.5, 2.5)
            g = QLinearGradient(x0, 0, x0 + bw, 0)
            g.setColorAt(0, QColor("#9A8CF0"))
            g.setColorAt(1, VIOLET)
            p.fillPath(bar, g)
        p.end()


# étapes du chargement : (message, modules, poids ≈ durée relative mesurée)
STEPS = [
    ("Calcul numérique…", ["numpy", "scipy.spatial", "scipy.optimize", "scipy.sparse"], 0.12),
    ("Moteur 3D (VTK)…", ["vtk"], 0.10),
    ("Vue 3D…", ["pyvista", "pyvistaqt"], 0.14),
    ("Géométrie (Manifold, trimesh)…", ["manifold3d", "trimesh"], 0.04),
    ("Calcul GPU…", ["atlas_fab.gpu"], 0.08),
    ("Outils et opérations…", ["atlas_fab.app"], 0.05),
]
WINDOW_WEIGHT = 0.47      # création de la fenêtre + premier affichage OpenGL


def load_with_splash(splash: Splash):
    """Importe les modules lourds étape par étape en faisant avancer la barre."""
    done = 0.0
    for msg, mods, w in STEPS:
        splash.set_progress(done, msg)
        for m in mods:
            try:
                importlib.import_module(m)
            except ImportError:
                pass
        done += w
    splash.set_progress(done, "Ouverture de la fenêtre…")
    return done
