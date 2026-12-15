"""Champ numérique qui accepte aussi une expression de variables (« L/2 + 3 ») : la valeur suit la variable."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox

from ..core.params import ExprError, evaluate, is_number

# fournisseur des valeurs courantes des variables (branché par la fenêtre principale)
VALUES = {"get": lambda: {}}


class ExprSpin(QDoubleSpinBox):
    """QDoubleSpinBox + expression. expr() : texte de l'expression liée, ou None si valeur simple."""
    exprChanged = Signal(object)

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._expr = None
        self._base_tip = ""
        self.setKeyboardTracking(False)

    # -- API
    def expr(self):
        return self._expr

    def setExpr(self, text):
        if text and not is_number(text):
            try:
                v = evaluate(text, VALUES["get"]())
            except ExprError:
                v = self.value()
            self._expr = str(text)
            self.setValue(v)
        else:
            self._expr = None
        self._style()

    def setToolTip(self, tip):
        self._base_tip = tip
        self._style()

    def _style(self):
        tip = self._base_tip
        if self._expr:
            tip = (tip + "\n" if tip else "") + f"Lié à l'expression : {self._expr}"
            self.setStyleSheet("QDoubleSpinBox { color: #b18cff; font-weight: 600; }")
        else:
            self.setStyleSheet("")
        tip = (tip + "\n" if tip else "") + "Accepte une valeur ou une expression de variables (ex. L/2 + 3)."
        super().setToolTip(tip)

    # -- saisie
    def _strip(self, text: str) -> str:
        t = text
        if self.prefix() and t.startswith(self.prefix()):
            t = t[len(self.prefix()):]
        suf = self.suffix()
        if suf and t.endswith(suf):
            t = t[: -len(suf)]
        return t.strip()

    def validate(self, text, pos):
        t = self._strip(text)
        if not t:
            return QValidator.Intermediate, text, pos
        return QValidator.Acceptable, text, pos

    def valueFromText(self, text):
        t = self._strip(text)
        if is_number(t):
            if self._expr is not None:
                self._expr = None
                self._style()
                self.exprChanged.emit(None)
            return float(t.replace(",", "."))
        try:
            v = evaluate(t, VALUES["get"]())
        except ExprError:
            return self.value()
        if t != self._expr:
            self._expr = t
            self._style()
            self.exprChanged.emit(t)
        return v

    def stepBy(self, steps):
        if self._expr is not None:                      # flèches / molette : on revient à une valeur simple
            self._expr = None
            self._style()
            self.exprChanged.emit(None)
        super().stepBy(steps)

    def textFromValue(self, v):
        return self.locale().toString(float(v), "f", self.decimals())

    def fixup(self, text):
        return text
