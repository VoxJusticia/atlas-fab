"""Description déclarative des opérations : l'interface génère le dialogue à partir des paramètres."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Param:
    key: str
    label: str
    default: Any
    min: float | None = None
    max: float | None = None
    step: float | None = None
    decimals: int = 3
    choices: list[str] | None = None   # liste déroulante si renseigné
    suffix: str = ""
    tip: str = ""


@dataclass
class OpResult:
    """Résultat riche : plusieurs maillages et/ou une sélection à appliquer sur le résultat."""
    meshes: list
    names: list[str] | None = None
    selection: Any = None               # masque de faces du 1er maillage


@dataclass
class Operation:
    key: str
    label: str                          # nom affiché dans les menus
    short: str                          # suffixe du nom d'objet créé
    func: Callable                      # func(mesh, **params) ou func(mesh_a, mesh_b, **params)
    params: list[Param] = field(default_factory=list)
    menu: str = "Maillage"
    needs_second: bool = False          # booléens : choisir un 2e objet
    uses_selection: bool = False        # reçoit selection=masque de faces (None = tout l'objet)
    requires_selection: bool = False    # refusée sans sélection
    always_new: bool = False            # le résultat est toujours un nouvel objet
    quick: bool = False                 # sans paramètre : pas de dialogue
    uses_placement: bool = False        # reçoit center, view_dir, surface_normal (sélection ou centre de la vue)
    uses_curve: bool = False            # reçoit curve=CurveData (courbe active, en coordonnées monde)
    live_selection: bool = False        # pinceau actif pendant le dialogue : la zone peinte est relue à chaque aperçu
    description: str = ""
    guide: Callable | None = None       # guide(maillage monde, params) -> [(pv.DataSet, options d'affichage)] : repères
                                        # dessinés pendant le réglage (ex. le plan de coupe)


REGISTRY: dict[str, Operation] = {}


def register(op: Operation) -> Operation:
    REGISTRY[op.key] = op
    return op


# Les bibliothèques C++ utilisées par les opérations (pymeshlab surtout) ne supportent pas deux calculs en même temps
# dans des fils différents : un aperçu en direct déjà « annulé » continue pourtant son appel C++ jusqu'au bout, et un
# nouvel aperçu ou « Appliquer » le croisait -> plantage (accès mémoire). Les calculs d'opérations passent donc un par
# un ; un calcul annulé pendant son attente abandonne sans démarrer.
RUN_LOCK = threading.RLock()


def run_locked(fn, *args, **kwargs):
    from ..core import cancel
    cancel.checkpoint()
    with RUN_LOCK:
        cancel.checkpoint()
        return fn(*args, **kwargs)
