"""Thème de l'interface : sombre (par défaut) ou clair, le violet d'Atlas-Fab (#7768D0) gardé dans les deux.

Les couleurs vives écrites dans les feuilles de style et les textes enrichis (pensées pour un fond sombre)
sont remplacées par des teintes plus foncées en thème clair : `adapt()` est appliqué à toutes les
feuilles de style et à tous les textes des étiquettes. Appliqué au démarrage (changer de thème demande de
relancer Atlas-Fab)."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette

VIOLET = "#7768D0"
current = "dark"

# couleur pensée pour fond sombre -> équivalent lisible sur fond clair
LIGHT_MAP = {
    "#aaa": "#5f5f68", "#aaaaaa": "#5f5f68", "#999": "#5f5f68", "#8a8a96": "#6a6a76", "#b8b8c4": "#4a4a55",
    "#8fb3ff": "#2f5fbf", "#9fe0ff": "#0077a0", "#4de1ff": "#007f9e",
    "#7cf29a": "#1f8a3e", "#8fd18f": "#2e7d32", "#59ff8f": "#1f8a3e", "#59c27a": "#2e7d32",
    "#ff9a6b": "#c0501f", "#ff9f2e": "#b86200", "#f2b33d": "#a86f00", "#ffcf6b": "#9a6b00",
    "#ffcf5a": "#9a6b00", "#ffd36a": "#9a6b00", "#ffe14d": "#8a7000",
    "#ff7070": "#c62828", "#ff8f8f": "#c62828", "#ff8080": "#c62828", "#ff6b6b": "#c62828",
    "#ff5ad6": "#b0208f", "#b9b0f0": "#5a4bb5", "#9d90ef": "#5a4bb5", "#9d93e6": "#5a4bb5",
    "#f1effb": "#2a2733", "#e8e8ee": "#2a2733", "#eeeaff": "#2a2733",
    "#2b2838": "#f4f2fb", "#3d3670": "#d4cff2", "#1d2a33": "#e6eef3",
}
_HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")


def adapt(text):
    """Couleurs d'un texte (feuille de style, HTML) adaptées au thème courant."""
    if current != "light" or not isinstance(text, str) or "#" not in text:
        return text
    out = _HEX.sub(lambda m: LIGHT_MAP.get(m.group(0).lower(), m.group(0)), text)
    return out.replace("color: white", "color: #1f1d26").replace("color:white", "color:#1f1d26")


def _patch_widgets():
    """En thème clair : setStyleSheet / setText / setHtml passent par adapt()."""
    from PySide6.QtWidgets import QLabel, QTextBrowser, QTextEdit, QWidget
    if getattr(QWidget, "_atlas_themed", False):
        return
    orig_css = QWidget.setStyleSheet
    QWidget.setStyleSheet = lambda self, css: orig_css(self, adapt(css))
    orig_txt = QLabel.setText
    QLabel.setText = lambda self, t: orig_txt(self, adapt(t))
    orig_init = QLabel.__init__

    def label_init(self, *args, **kw):
        if args and isinstance(args[0], str):
            args = (adapt(args[0]),) + args[1:]
        orig_init(self, *args, **kw)
    QLabel.__init__ = label_init
    for cls in (QTextBrowser, QTextEdit):
        orig_html = cls.setHtml
        cls.setHtml = (lambda o: (lambda self, h: o(self, adapt(h))))(orig_html)
    QWidget._atlas_themed = True


def apply(app, name: str = "dark"):
    global current
    current = "light" if name == "light" else "dark"
    app.setStyle("Fusion")
    p = QPalette()
    if current == "light":
        _patch_widgets()
        from . import icons
        icons.COLOR, icons.COLOR_ACTIVE, icons.COLOR_DISABLED = "#3b3946", "#000000", "#a8a8b0"
        icons.icon.cache_clear()
        base, text = QColor(255, 255, 255), QColor(30, 30, 36)
        roles = [(QPalette.Window, QColor(238, 237, 242)), (QPalette.WindowText, text), (QPalette.Base, base),
                 (QPalette.AlternateBase, QColor(244, 243, 249)), (QPalette.Text, text),
                 (QPalette.Button, QColor(246, 245, 250)), (QPalette.ButtonText, text),
                 (QPalette.Highlight, QColor(VIOLET)), (QPalette.HighlightedText, Qt.white),
                 (QPalette.ToolTipBase, QColor(255, 255, 240)), (QPalette.ToolTipText, text),
                 (QPalette.PlaceholderText, QColor(120, 120, 128))]
        dis = QColor(160, 160, 166)
    else:
        base, text = QColor(45, 45, 48), QColor(225, 225, 225)
        roles = [(QPalette.Window, QColor(37, 37, 40)), (QPalette.WindowText, text), (QPalette.Base, base),
                 (QPalette.AlternateBase, QColor(52, 52, 56)), (QPalette.Text, text), (QPalette.Button, base),
                 (QPalette.ButtonText, text), (QPalette.Highlight, QColor(VIOLET)),
                 (QPalette.HighlightedText, Qt.white), (QPalette.ToolTipBase, base), (QPalette.ToolTipText, text)]
        dis = QColor(110, 110, 110)
    for role, col in roles:
        p.setColor(role, col)
    p.setColor(QPalette.Disabled, QPalette.Text, dis)
    p.setColor(QPalette.Disabled, QPalette.ButtonText, dis)
    p.setColor(QPalette.Disabled, QPalette.WindowText, dis)
    app.setPalette(p)
    app.setStyleSheet("QToolBar { spacing: 3px; border: none; } "
                      f"QToolButton:checked {{ background: {VIOLET}; border-radius: 3px; }}")


def ribbon_text() -> tuple[str, str, str]:
    """(texte d'onglet, texte d'onglet actif, fond de survol) du ruban selon le thème."""
    if current == "light":
        return "#4a4a55", "#1f1d26", "#dcd8f3"
    return "#b8b8c4", "white", "#3d3670"
