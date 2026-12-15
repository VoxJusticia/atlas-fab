"""Correspondance souris -> caméra, entièrement réglable.

Le clic gauche n'est jamais utilisé par la caméra (sélection / outil actif). Chaque action caméra
(tourner, déplacer, zoomer) reçoit jusqu'à deux gestes parmi GESTURES. La molette zoome (sens, vitesse,
vers le curseur ou vers le centre réglables).
"""
from __future__ import annotations

import json

GESTURES = [
    ("none", "—"),
    ("right", "Clic droit"),
    ("middle", "Molette (clic)"),
    ("middle+right", "Molette (clic) + clic droit"),
    ("shift+right", "Maj + clic droit"),
    ("ctrl+right", "Ctrl + clic droit"),
    ("alt+right", "Alt + clic droit"),
    ("shift+middle", "Maj + molette (clic)"),
    ("ctrl+middle", "Ctrl + molette (clic)"),
    ("alt+middle", "Alt + molette (clic)"),
]
GESTURE_LABEL = dict(GESTURES)
ACTIONS = [("rotate", "Tourner"), ("pan", "Déplacer (pan)"), ("zoom", "Zoomer (glisser)")]

PRESETS = {
    "CATIA / FreeCAD (CAO)": dict(rotate=["middle+right", "none"], pan=["right", "middle"],
                                  zoom=["ctrl+right", "ctrl+middle"]),
    "Atlas classique": dict(rotate=["middle", "right"], pan=["shift+middle", "shift+right"],
                            zoom=["ctrl+middle", "ctrl+right"]),
    "Blender": dict(rotate=["middle", "none"], pan=["shift+middle", "right"], zoom=["ctrl+middle", "none"]),
    "SolidWorks": dict(rotate=["middle", "none"], pan=["ctrl+middle", "right"], zoom=["shift+middle", "none"]),
    "Fusion 360 / Inventor": dict(rotate=["shift+middle", "none"], pan=["middle", "right"],
                                  zoom=["ctrl+middle", "none"]),
}
DEFAULT_PRESET = "CATIA / FreeCAD (CAO)"
DEFAULT = dict(**{k: list(v) for k, v in PRESETS[DEFAULT_PRESET].items()},
               wheel_invert=False, wheel_speed=1.0, wheel_to_cursor=True, preset=DEFAULT_PRESET)


def normalized(m: dict | None) -> dict:
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULT.items()}
    for k, v in (m or {}).items():
        if k in out:
            out[k] = v
    for a, _ in ACTIONS:
        g = list(out[a]) + ["none", "none"]
        out[a] = [x if x in GESTURE_LABEL else "none" for x in g[:2]]
    return out


def dumps(m: dict) -> str:
    return json.dumps(normalized(m))


def loads(s) -> dict:
    try:
        return normalized(json.loads(s)) if s else normalized(None)
    except (TypeError, ValueError):
        return normalized(None)


def matching_preset(m: dict) -> str | None:
    for name, p in PRESETS.items():
        if all(sorted(m[a]) == sorted(p[a]) for a, _ in ACTIONS):
            return name
    return None


def gesture_key(held: set, shift: bool, ctrl: bool, alt: bool) -> str | None:
    """Geste courant d'après les boutons maintenus et les touches."""
    if {"middle", "right"} <= held:
        return "middle+right"
    if not held:
        return None
    b = "middle" if "middle" in held else "right"
    if ctrl:
        return "ctrl+" + b
    if shift:
        return "shift+" + b
    if alt:
        return "alt+" + b
    return b


def action_for(m: dict, gesture: str | None) -> str | None:
    if gesture is None:
        return None
    for a, _ in ACTIONS:
        if gesture in m[a]:
            return a
    # un modificateur non attribué : on retombe sur le bouton seul
    if "+" in gesture and gesture != "middle+right":
        return action_for(m, gesture.split("+")[1])
    return None


def conflicts(m: dict) -> list[str]:
    seen, out = {}, []
    for a, label in ACTIONS:
        for g in m[a]:
            if g == "none":
                continue
            if g in seen and seen[g] != label:
                out.append(f"« {GESTURE_LABEL[g]} » est utilisé pour « {seen[g]} » et « {label} »")
            seen[g] = label
    return out


def describe(m: dict) -> str:
    parts = []
    for a, label in ACTIONS:
        gs = [GESTURE_LABEL[g] for g in m[a] if g != "none"]
        if gs:
            parts.append(f"{label.split(' (')[0].lower()} : {' ou '.join(gs).lower()}")
    return " · ".join(parts) + " · molette : zoom"
