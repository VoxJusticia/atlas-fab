"""Variables de conception (paramètres nommés) : « L = 60 », « e = L / 20 », « n = 6 ».
Évaluation sûre (pas d'eval Python) : nombres, + - * / ^ ** %, parenthèses, fonctions mathématiques, pi.
Les variables sont utilisées dans les cotes d'esquisse et les réglages des fonctions (ex. « L/2 + 3 »)."""
from __future__ import annotations

import ast
import math
import operator
import re

FUNCS = {
    "sin": lambda x: math.sin(math.radians(x)), "cos": lambda x: math.cos(math.radians(x)),
    "tan": lambda x: math.tan(math.radians(x)), "asin": lambda x: math.degrees(math.asin(x)),
    "acos": lambda x: math.degrees(math.acos(x)), "atan": lambda x: math.degrees(math.atan(x)),
    "sqrt": math.sqrt, "abs": abs, "min": min, "max": max, "round": round, "floor": math.floor,
    "ceil": math.ceil, "log": math.log, "exp": math.exp,
}
CONSTS = {"pi": math.pi}
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ExprError(ValueError):
    pass


def _prep(text: str) -> str:
    t = str(text).strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    # virgule décimale française : « 2,5 » -> « 2.5 » (mais pas « max(a, b) »)
    t = re.sub(r"(?<=\d),(?=\d)", ".", t)
    for suf in (" mm", "mm", "°", " deg"):
        if t.endswith(suf):
            t = t[: -len(suf)].strip()
    return t


def is_number(text) -> bool:
    try:
        float(_prep(text))
        return True
    except (TypeError, ValueError):
        return False


def names_in(text: str) -> set:
    try:
        tree = ast.parse(_prep(text), mode="eval")
    except SyntaxError:
        return set()
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id not in FUNCS and n.id not in CONSTS}


def evaluate(text, values: dict | None = None) -> float:
    values = values or {}
    t = _prep(text)
    if not t:
        raise ExprError("expression vide")
    try:
        tree = ast.parse(t, mode="eval")
    except SyntaxError:
        raise ExprError(f"« {text} » n'est pas une expression valide") from None

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.Name):
            if n.id in values:
                return float(values[n.id])
            if n.id in CONSTS:
                return CONSTS[n.id]
            raise ExprError(f"variable inconnue : {n.id}")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
            return float(FUNCS[n.func.id](*[ev(a) for a in n.args]))
        raise ExprError(f"« {text} » : élément non autorisé")
    try:
        v = ev(tree)
    except ExprError:
        raise
    except (ZeroDivisionError, ValueError, OverflowError, TypeError) as exc:
        raise ExprError(f"« {text} » : {exc}") from None
    if not math.isfinite(v):
        raise ExprError(f"« {text} » : résultat non fini")
    return float(v)


def solve_table(rows: list) -> tuple[dict, dict]:
    """rows = [{name, expr, comment}] (l'ordre n'importe pas). Renvoie (valeurs, erreurs par nom)."""
    exprs = {r["name"]: r["expr"] for r in rows if r.get("name")}
    values, errors = {}, {}
    for name in exprs:
        if not NAME_RE.match(name) or name in FUNCS or name in CONSTS:
            errors[name] = "nom invalide (lettres, chiffres, _ ; pas un nom de fonction)"
    pending = {n for n in exprs if n not in errors}
    while pending:
        progress = False
        for n in sorted(pending):
            deps = names_in(exprs[n])
            if n in deps:
                errors[n] = "se référence elle-même"
            elif deps & (pending - {n}):
                continue
            else:
                try:
                    values[n] = evaluate(exprs[n], values)
                except ExprError as exc:
                    errors[n] = str(exc)
            pending.discard(n)
            progress = True
            break
        if not progress:
            for n in pending:
                errors[n] = "référence circulaire"
            break
    return values, errors


def used_in_text(name: str, text: str) -> bool:
    return name in names_in(text)
