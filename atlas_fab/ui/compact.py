"""Panneaux latéraux compressibles.

Quand le panneau devient trop étroit, chaque bouton dont le texte ne tient plus dans sa place
n'affiche que son icône (le texte passe en infobulle) ; les titres de groupes sont abrégés (« … »),
les libellés longs vont à la ligne et les listes déroulantes acceptent de rétrécir.
Rien n'est jamais coupé : si le contenu reste plus large, une barre de défilement horizontale apparaît.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QGroupBox, QLabel, QLayout, QPushButton, QScrollArea,
                               QToolButton, QWidget)

_FULL = "atlas_full_text"
_TIP = "atlas_full_tip"
_STYLE = "atlas_full_style"
SHORT = "atlas_short"      # libellé court facultatif (sinon : texte sans la parenthèse)


def short_text(b, full: str) -> str:
    sh = b.property(SHORT)
    if sh:
        return sh
    import re
    return re.sub(r"\s*\([^)]*\)", "", full).strip() or full


def _layout_of(w: QWidget) -> QLayout | None:
    p = w.parentWidget()
    if p is None or p.layout() is None:
        return None

    def find(lay):
        for i in range(lay.count()):
            it = lay.itemAt(i)
            if it.widget() is w:
                return lay
            if it.layout() is not None:
                r = find(it.layout())
                if r is not None:
                    return r
        return None
    return find(p.layout())


def _columns(lay: QLayout | None, w: QWidget) -> tuple[int, int]:
    """(nombre de colonnes de la rangée, colonnes occupées par le widget)."""
    if lay is None:
        return 1, 1
    from PySide6.QtWidgets import QGridLayout, QHBoxLayout
    if isinstance(lay, QHBoxLayout):
        return max(1, sum(1 for i in range(lay.count()) if lay.itemAt(i).widget() is not None)), 1
    if isinstance(lay, QGridLayout):
        idx = lay.indexOf(w)
        span = lay.getItemPosition(idx)[3] if idx >= 0 else 1
        return max(1, lay.columnCount()), max(1, span)
    return 1, 1


class Compactor(QObject):
    """À installer sur le QScrollArea d'un panneau latéral."""

    def __init__(self, scroll: QScrollArea):
        super().__init__(scroll)
        self.scroll = scroll
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setMinimumWidth(120)
        scroll.viewport().installEventFilter(self)
        if scroll.widget() is not None:      # changement de page / de contenu du panneau
            scroll.widget().installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self.update)
        self._busy = False

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Resize, QEvent.Show, QEvent.LayoutRequest):
            self._timer.start()
        return False

    def refresh(self):
        self._timer.start()

    # ------------------------------------------------------------------
    def _prepare(self, panel: QWidget):
        for lab in panel.findChildren(QLabel):
            if not lab.wordWrap() and len(lab.text()) > 40 and lab.pixmap().isNull():
                lab.setWordWrap(True)
        for sb in panel.findChildren(QAbstractSpinBox):   # sinon largeur mini = plus grande valeur possible
            if sb.property("atlas_sb") is None:
                sb.setProperty("atlas_sb", True)
                sb.setMinimumWidth(48)
        for cb in panel.findChildren(QComboBox):
            if cb.property("atlas_cb") is None:
                cb.setProperty("atlas_cb", True)
                cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                cb.setMinimumContentsLength(6)

    def update(self):
        panel = self.scroll.widget()
        if panel is None or self._busy:
            return
        self._busy = True
        try:
            self._prepare(panel)
            width = self.scroll.viewport().width()
            # décision par groupe de boutons (même rangée / même grille / même groupe) : tous ensemble
            groups: dict[int, list] = {}
            for b in panel.findChildren(QAbstractButton):
                info = self._button_info(panel, b, width)
                if info is not None:
                    lay = _layout_of(b)
                    groups.setdefault(id(lay) if lay is not None else id(b), []).append((b, *info))
            for items in groups.values():
                # 0 = texte complet, 1 = libellé court, 2 = icône seule ; le même niveau pour tout le groupe
                if all(need <= avail for _, _, need, _, avail in items):
                    level = 0
                elif all(need_s <= avail for _, _, _, need_s, avail in items):
                    level = 1
                else:
                    level = 2
                for b, full, _, _, _ in items:
                    self._apply(b, full, level)
            for g in panel.findChildren(QGroupBox):
                self._fit_group(panel, g, width)
        finally:
            self._busy = False

    def _avail(self, panel, w, width):
        x = w.mapTo(panel, QPoint(0, 0)).x()
        lay = _layout_of(w)
        n, span = _columns(lay, w)
        sp = lay.spacing() if lay is not None and lay.spacing() >= 0 else 6
        if n > 1:
            # bord gauche de la rangée = bord gauche du premier widget de la rangée
            xs = [lay.itemAt(i).widget().mapTo(panel, QPoint(0, 0)).x()
                  for i in range(lay.count()) if lay.itemAt(i).widget() is not None]
            x = min(xs) if xs else x
        return (width - 2 * x - sp * (n - 1)) / n * span + sp * (span - 1)

    def _button_info(self, panel, b: QAbstractButton, width):
        """(texte complet, largeur nécessaire avec texte, largeur disponible) ou None si non concerné."""
        if not b.isVisibleTo(panel) or b.icon().isNull():
            return None
        if isinstance(b, QToolButton) and b.defaultAction() is not None:
            full = b.defaultAction().iconText() or b.defaultAction().text()
        else:
            full = b.property(_FULL)
            if full is None:
                if not b.text():
                    return None
                full = b.text()
                b.setProperty(_FULL, full)
                b.setProperty(_TIP, b.toolTip())
                b.setProperty(_STYLE, b.styleSheet())
        if not full:
            return None
        extra = b.iconSize().width() + 24
        if isinstance(b, QToolButton) and b.popupMode() == QToolButton.InstantPopup and b.menu() is not None:
            extra += 14
        fm = b.fontMetrics()
        need = fm.horizontalAdvance(full.replace("&", "")) + extra
        need_s = fm.horizontalAdvance(short_text(b, full).replace("&", "")) + extra
        return full, need, need_s, self._avail(panel, b, width)

    def _apply(self, b: QAbstractButton, full: str, level: int):
        compact = level == 2
        if isinstance(b, QToolButton):
            b.setToolButtonStyle(Qt.ToolButtonIconOnly if compact else Qt.ToolButtonTextBesideIcon)
            if b.defaultAction() is None:
                b.setToolTip(full if compact else (b.property(_TIP) or ""))
            return
        if compact:
            if b.text():
                b.setText("")
                tip = b.property(_TIP) or ""
                b.setToolTip(full + (f"\n{tip}" if tip and tip != full else ""))
                b.setStyleSheet((b.property(_STYLE) or "").replace("text-align: left;", ""))
        else:
            want = full if level == 0 else short_text(b, full)
            if b.text() != want:
                b.setText(want)
                tip = b.property(_TIP) or ""
                b.setToolTip(tip if want == full else full + (f"\n{tip}" if tip and tip != full else ""))
                b.setStyleSheet(b.property(_STYLE) or "")

    def _fit_group(self, panel, g: QGroupBox, width):
        if not g.isVisibleTo(panel):
            return
        full = g.property(_FULL)
        if full is None:
            full = g.title()
            g.setProperty(_FULL, full)
        avail = width - 2 * g.mapTo(panel, QPoint(0, 0)).x() - 24
        el = g.fontMetrics().elidedText(full, Qt.ElideRight, max(int(avail), 30))
        if el != g.title():
            g.setTitle(el)
            g.setToolTip(full if el != full else "")


def install(scroll: QScrollArea) -> Compactor:
    c = Compactor(scroll)
    scroll.setProperty("atlas_compactor", True)
    scroll._atlas_compactor = c   # garde une référence Python
    return c


__all__ = ["Compactor", "install", "QPushButton"]
