"""Visite guidée (premier lancement, puis Aide › Visite guidée) : 5 bulles successives montrant le ruban,
la vue et la souris, le panneau Scène, l'Historique et l'aide F1. La zone décrite est entourée en violet."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

VIOLET = "#7768D0"


def steps(win):
    help_btn = next((b for b in win.ribbon.findChildren(QToolButton) if b.defaultAction() is win.a.get("help")),
                    win.ribbon)
    return [
        ("Le ruban", win.ribbon,
         "Les commandes rangées par métier : <b>Accueil</b>, Sélection, Modifier, Courbes, Maillage, CAO, "
         "Impression, Analyse, Orthoprothèse. Le bouton <b>☰ Menu</b> donne la liste complète, avec les raccourcis. "
         "À droite, le bloc <b>Vue</b> : navigation, affichage, coupe, grille, cotes."),
        ("La vue 3D et la souris", win.viewport,
         "<b>Clic gauche</b> : choisir un objet ou une face. <b>Clic droit glissé</b> : déplacer. "
         "<b>Molette (clic) + clic droit</b> : tourner. <b>Molette</b> : zoom.<br>Le <b>cube</b> en haut à "
         "droite oriente la vue : clic sur une face, une arête ou un coin ; la maison revient à la vue d'accueil, "
         "le cadre montre tout. Souris réglable dans Paramètres."),
        ("La scène", win.scene_dock,
         "La liste des objets : couleur, visibilité, position, échelle. Dessous, l'encart d'infos de l'objet "
         "(dimensions, volume, triangles, fermé ou non)."),
        ("L'historique", win.history_dock,
         "Chaque opération est une étape nommée. <b>Clic</b> : revenir à cette étape. <b>Double-clic</b> sur "
         "une opération réglable : la refaire avec d'autres réglages, les étapes suivantes sont recalculées."),
        ("L'aide", help_btn,
         "<b>F1</b> : le guide et la liste de toutes les commandes avec leurs raccourcis, cherchable. "
         "Cette visite se relance depuis Aide › Visite guidée."),
    ]


class _Frame(QWidget):
    """Cadre violet autour de la zone décrite (fenêtre transparente, ne capte pas la souris)."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(VIOLET))
        pen.setWidth(4)
        p.setPen(pen)
        p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 6, 6)


class _Bubble(QWidget):
    def __init__(self, tour):
        super().__init__(tour.win, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setObjectName("tourBubble")
        self.setStyleSheet(f"QWidget#tourBubble {{ background: #2b2838; border: 2px solid {VIOLET}; "
                           "border-radius: 8px; } QLabel { color: #eeeaff; }")
        self.setFixedWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 10)
        self.title = QLabel()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.count = QLabel()
        self.count.setStyleSheet("color: #9d93e6;")
        lay.addWidget(self.title)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        row.addWidget(self.count)
        row.addStretch(1)
        self.skip = QPushButton("Passer")
        self.prev = QPushButton("Précédent")
        self.next = QPushButton("Suivant")
        self.next.setDefault(True)
        for b in (self.skip, self.prev, self.next):
            row.addWidget(b)
        lay.addLayout(row)
        self.skip.clicked.connect(tour.stop)
        self.prev.clicked.connect(lambda: tour.go(tour.i - 1))
        self.next.clicked.connect(lambda: tour.go(tour.i + 1))


class Tour:
    def __init__(self, win):
        self.win = win
        self.i = 0
        self.steps = steps(win)
        self.bubble = _Bubble(self)
        self.frame = _Frame()

    def start(self):
        self.go(0)

    def stop(self):
        self.bubble.close()
        self.frame.close()
        self.win.settings.setValue("ui/tour_done", True)
        self.win._tour = None

    def go(self, i: int):
        if i >= len(self.steps):
            self.stop()
            return
        self.i = max(0, i)
        title, target, text = self.steps[self.i]
        for dock in (self.win.scene_dock, self.win.history_dock):
            if target is dock:
                dock.show()
                dock.raise_()
        b = self.bubble
        b.title.setText(f"<b style='font-size:11pt'>{title}</b>")
        b.text.setText(text)
        b.count.setText(f"{self.i + 1} / {len(self.steps)}")
        b.prev.setEnabled(self.i > 0)
        b.next.setText("Terminer" if self.i == len(self.steps) - 1 else "Suivant")
        b.adjustSize()
        r = QRect(target.mapToGlobal(QPoint(0, 0)), target.size())
        self.frame.setGeometry(r.adjusted(-4, -4, 4, 4))
        self.frame.show()
        self.frame.raise_()
        screen = self.win.screen().availableGeometry()
        w, h = b.width(), b.sizeHint().height()
        # sous la zone si possible, sinon à l'intérieur (zones hautes comme la vue 3D)
        x = min(max(r.left() + 20, screen.left() + 8), screen.right() - w - 8)
        y = r.bottom() + 12
        if y + h > screen.bottom() - 8:
            y = r.top() + 40 if r.height() > h + 80 else max(screen.top() + 8, r.top() - h - 12)
            x = min(max(r.center().x() - w // 2, screen.left() + 8), screen.right() - w - 8) \
                if r.width() > 2 * w else x
        b.move(x, y)
        b.show()
        b.raise_()
