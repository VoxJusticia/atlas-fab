"""À propos d'Atlas-Fab : version, bibliothèques utilisées et leurs licences, dossier des journaux."""
from __future__ import annotations

import platform
import sys
from importlib import metadata

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from .. import __version__

# (paquet, nom affiché, licence, rôle)
LIBS = [
    ("PySide6", "Qt for Python (PySide6)", "LGPL v3", "interface"),
    ("vtk", "VTK", "BSD 3 clauses", "rendu 3D"),
    ("pyvista", "PyVista", "MIT", "vue 3D"),
    ("pyvistaqt", "pyvistaqt", "MIT", "vue 3D dans Qt"),
    ("numpy", "NumPy", "BSD 3 clauses", "calcul"),
    ("scipy", "SciPy", "BSD 3 clauses", "calcul"),
    ("manifold3d", "Manifold", "Apache 2.0", "booléens exacts"),
    ("trimesh", "trimesh", "MIT", "maillages, formats"),
    ("pymeshlab", "PyMeshLab (MeshLab)", "GPL v3", "réparation, remaillage, quads"),
    ("cadquery-ocp", "OpenCASCADE (OCP)", "LGPL v2.1", "STEP, surfaces exactes"),
    ("qtawesome", "QtAwesome / Material Design Icons", "MIT / Apache 2.0", "icônes"),
    ("contourpy", "ContourPy", "BSD 3 clauses", "contours"),
    ("cupy-cuda12x", "CuPy", "MIT", "calcul GPU (optionnel)"),
]


def versions() -> list[tuple[str, str, str, str]]:
    out = []
    for pkg, name, lic, role in LIBS:
        try:
            v = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            v = "non installé"
        out.append((name, v, lic, role))
    return out


class AboutDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("À propos d'Atlas-Fab")
        self.resize(560, 560)
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        from pathlib import Path
        logo = Path(__file__).resolve().parent.parent / "resources" / "atlas.png"
        if logo.exists():
            pic = QLabel()
            pic.setPixmap(QPixmap(str(logo)).scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            head.addWidget(pic)
        title = QLabel(f"<h2 style='margin:0'>Atlas-Fab {__version__}</h2>"
                       "Modeleur STL / STEP : réparation de scans, modification, CAO, contrôle, impression 3D."
                       f"<br><span style='color:#8a8a96'>Python {platform.python_version()} · "
                       f"{platform.system()} {platform.release()}</span>")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        lay.addLayout(head)
        rows = "".join(f"<tr><td><b>{n}</b></td><td>{v}</td><td>{lic}</td><td style='color:#8a8a96'>{r}</td></tr>"
                       for n, v, lic, r in versions())
        txt = QTextBrowser()
        txt.setHtml("<h3>Bibliothèques utilisées</h3><table cellspacing=5>"
                    "<tr><th align=left>Bibliothèque</th><th align=left>Version</th><th align=left>Licence</th>"
                    "<th align=left>Rôle</th></tr>" + rows + "</table>"
                    "<p>Chaque bibliothèque reste soumise à sa propre licence.</p>"
                    "<h3>Licence d'Atlas-Fab</h3><p>© 2026 VoxJusticia · logiciel libre sous licence "
                    "<b>GNU GPL v3</b>, fourni <b>sans aucune garantie</b>. "
                    "<b>Ce n'est pas un dispositif médical</b> : toute pièce destinée à un patient doit être "
                    "contrôlée par une personne qualifiée.</p>"
                    "<p><b>100 % vibecoding</b> : tout le code d'Atlas-Fab a été écrit par une IA (Claude Code, "
                    "d'Anthropic), à partir des consignes, essais et retours de l'auteur.</p>")
        lay.addWidget(txt, 1)
        from ..log import log_dir
        d = log_dir()
        logs = QLabel(f"Journaux : <code>{d}</code>")
        logs.setTextInteractionFlags(Qt.TextSelectableByMouse)
        logs.setWordWrap(True)
        lay.addWidget(logs)
        row = QHBoxLayout()
        b = QPushButton("Ouvrir le dossier des journaux")
        b.clicked.connect(lambda: (d.mkdir(parents=True, exist_ok=True),
                                   QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))))
        row.addWidget(b)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Close).setText("Fermer")
        row.addWidget(bb)
        lay.addLayout(row)
