"""Scène : liste d'objets, objet actif, annulation, application des résultats d'opérations."""
from __future__ import annotations

import itertools
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, Signal

from .curves import Curve
from .mesh import Mesh

DEFAULT_OBJECT_COLOR = "#7768D0"
DEFAULT_BACKGROUND = "#4B4B4B"

_ids = itertools.count(1)


def _copy_cad(cad):
    if cad is None:
        return None
    import copy as _c
    return dict(base=cad.get("base"), features=_c.deepcopy(cad.get("features", [])))


@dataclass
class SceneObject:
    name: str
    mesh: Mesh                                   # coordonnées locales
    color: str = DEFAULT_OBJECT_COLOR
    opacity: float = 1.0
    visible: bool = True
    scale: np.ndarray = field(default_factory=lambda: np.ones(3))
    translation: np.ndarray = field(default_factory=lambda: np.zeros(3))
    rotation: np.ndarray = field(default_factory=lambda: np.eye(3))
    source_brep: Any = None                      # TopoDS_Shape si importé d'un STEP et non modifié
    selection: np.ndarray | None = None          # masque booléen des faces sélectionnées
    curves: list = field(default_factory=list)   # list[Curve], points dans le repère local
    dims: list = field(default_factory=list)     # cotes gardées (dict, points dans le repère local)
    mask: np.ndarray | None = None               # sommets protégés de la sculpture (masque)
    cad: dict | None = None                      # arbre de construction (pièce CAO paramétrique), cadsolid
    material: str | None = None                  # matière (massprops.MATERIALS) ; densité perso : « Nom|1.23 »
    group: str | None = None                     # nom du groupe dans la liste des objets (None = sans groupe)
    id: int = field(default_factory=lambda: next(_ids))

    def __post_init__(self):
        self.pivot = self.mesh.center()

    def set_mesh(self, mesh: Mesh):
        same_vertices = self.mesh is not None and mesh.n_vertices == self.mesh.n_vertices
        self.mesh = mesh
        self.pivot = mesh.center()
        self.selection = None
        if not same_vertices:
            self.mask = None                     # autres sommets : le masque n'a plus de sens

    def selected_count(self) -> int:
        return 0 if self.selection is None else int(self.selection.sum())

    def matrix(self) -> np.ndarray:
        """Monde = T(translation) · T(pivot) · R · S · T(-pivot) : échelle/rotation autour du centre."""
        m = np.eye(4)
        rs = self.rotation @ np.diag(self.scale)
        m[:3, :3] = rs
        m[:3, 3] = self.translation + self.pivot - rs @ self.pivot
        return m

    def apply_world(self, w: np.ndarray):
        """Compose une transformation rigide monde (4×4) : nouveau monde = w · ancien monde."""
        old = self.matrix()
        r = w[:3, :3] @ self.rotation
        rs = r @ np.diag(self.scale)
        t_new = w[:3, :3] @ old[:3, 3] + w[:3, 3]
        self.rotation = r
        self.translation = t_new - self.pivot + rs @ self.pivot

    def has_transform(self) -> bool:
        return not np.allclose(self.matrix(), np.eye(4))

    def world_mesh(self) -> Mesh:
        return self.mesh.transformed(self.matrix()) if self.has_transform() else self.mesh

    def bake_curves(self):
        """Passe les courbes dans le repère monde (avant de remettre la transformation à zéro)."""
        if self.has_transform():
            m = self.matrix()
            for c in self.curves:
                if len(c.points):
                    c.points = c.points @ m[:3, :3].T + m[:3, 3]
            k = float(np.mean(np.abs(self.scale)))
            for d in self.dims:                  # cotes : même passage au repère monde
                d["points"] = (np.asarray(d["points"], float) @ m[:3, :3].T + m[:3, 3]).tolist()
                if "normal" in d:
                    n = m[:3, :3] @ np.asarray(d["normal"], float)
                    d["normal"] = (n / max(np.linalg.norm(n), 1e-30)).tolist()
                for key in ("radius", "height"):
                    if key in d:
                        d[key] = float(d[key]) * k

    def reset_transform(self):
        self.scale = np.ones(3)
        self.translation = np.zeros(3)
        self.rotation = np.eye(3)

    def snapshot(self) -> dict:
        return dict(mesh=self.mesh, pivot=self.pivot.copy(), scale=self.scale.copy(),
                    translation=self.translation.copy(), rotation=self.rotation.copy(),
                    source_brep=self.source_brep, selection=self.selection, mask=self.mask,
                    dims=[dict(d) for d in self.dims], cad=_copy_cad(self.cad),
                    curves=[(c.id, c.name, c.points.copy(), c.closed) for c in self.curves])

    def restore(self, s: dict):
        self.mesh, self.pivot = s["mesh"], s["pivot"]
        self.scale, self.translation, self.rotation = s["scale"], s["translation"], s["rotation"]
        self.source_brep = s["source_brep"]
        self.selection = s.get("selection")
        self.mask = s.get("mask")
        if "dims" in s:
            self.dims = [dict(d) for d in s["dims"]]
        if "cad" in s:
            self.cad = _copy_cad(s["cad"])
        if "curves" in s:
            restored = []
            for cid, name, pts, closed in s["curves"]:
                c = Curve(name, pts.copy(), closed)
                c.id = cid
                restored.append(c)
            self.curves = restored


class Document(QObject):
    objectAdded = Signal(object)          # SceneObject
    objectRemoved = Signal(int)           # id
    objectChanged = Signal(object, bool)  # SceneObject, géométrie modifiée ?
    activeChanged = Signal(object)        # SceneObject | None
    selectionChanged = Signal(object)     # SceneObject
    curvesChanged = Signal(object)        # SceneObject (courbes ajoutées / modifiées / supprimées)
    modifiedChanged = Signal(bool)
    sketchesChanged = Signal()            # esquisses de l'atelier CAO ajoutées / modifiées / supprimées
    historyChanged = Signal()             # pile d'annulation / rétablissement modifiée

    UNDO_LIMIT = 50
    UNDO_MEMORY = 1_500_000_000       # octets de maillages gardés pour l'annulation (≈ 1,5 Go)

    def __init__(self):
        super().__init__()
        self.objects: list[SceneObject] = []
        self.active: SceneObject | None = None
        self._undo: list[tuple] = []
        self._redo: list[tuple] = []
        self._undo_lbl: list[str] = []     # libellé de chaque étape (panneau Historique)
        self._redo_lbl: list[str] = []
        self._undo_meta: list = []         # « recette » de l'étape (opération + réglages) si on peut la rejouer
        self._redo_meta: list = []
        self._recipe: dict | None = None
        self.last_created: list[int] = []  # objets créés par le dernier apply_result
        self._hint: str | None = None
        self._group: list | None = None
        self.revision = 0                  # augmente à chaque modification (sauvegarde auto)
        self.modified = False
        self.objectAdded.connect(self._touch)
        self.objectRemoved.connect(self._touch)
        self.objectChanged.connect(self._touch)
        self.curvesChanged.connect(self._touch)
        self.active_curve: Curve | None = None
        self.sketches: list = []              # list[cad.SketchObject]
        self.features: list = []              # historique des fonctions (textes)
        self.params: list = []                # variables de conception [{name, expr, comment}]
        self.planes: list = []                # plans de construction (voir core/planes.py)
        self.mates: list = []                 # contraintes d'assemblage (voir core/assembly.py)
        self.sketchesChanged.connect(self._touch)

    def _touch(self, *_):
        self.revision += 1
        self.set_modified(True)
        if self._group is None and self._undo:
            self._trim()        # après le remplacement : l'ancien maillage n'est plus affiché, il compte

    def set_modified(self, value: bool):
        if value != self.modified:
            self.modified = value
            self.modifiedChanged.emit(value)

    def clear(self):
        for obj in list(self.objects):
            self.remove(obj, undoable=False)
        self.sketches.clear()
        self.features.clear()
        self.params.clear()
        self.planes.clear()
        self.mates.clear()
        self.sketchesChanged.emit()
        self.clear_history()
        self.set_modified(False)

    def set_selection(self, obj: SceneObject, mask: np.ndarray | None):
        if mask is not None and not mask.any():
            mask = None
        obj.selection = mask
        self.selectionChanged.emit(obj)

    # --------------------------------------------------------------- accès
    def get(self, obj_id: int) -> SceneObject | None:
        return next((o for o in self.objects if o.id == obj_id), None)

    def param_values(self) -> dict:
        from .params import solve_table
        return solve_table(self.params)[0]

    def unique_name(self, base: str) -> str:
        names = {o.name for o in self.objects} | {s.name for s in self.sketches}
        if base not in names:
            return base
        i = 2
        while f"{base} ({i})" in names:
            i += 1
        return f"{base} ({i})"

    # ---------------------------------------------------------- mutations
    def add(self, obj: SceneObject, undoable: bool = True) -> SceneObject:
        obj.name = self.unique_name(obj.name)
        self.objects.append(obj)
        if undoable:
            self._push(("add", obj.id))
        self.objectAdded.emit(obj)
        self.set_active(obj)
        return obj

    def remove(self, obj: SceneObject, undoable: bool = True):
        if obj not in self.objects:
            return
        idx = self.objects.index(obj)
        self.objects.remove(obj)
        if undoable:
            self._push(("remove", obj, idx))
        self.objectRemoved.emit(obj.id)
        if self.active is obj:
            self.set_active(self.objects[-1] if self.objects else None)

    def set_active(self, obj: SceneObject | None):
        if obj is not self.active:
            self.active = obj
            self.activeChanged.emit(obj)

    def notify(self, obj: SceneObject, geometry: bool = False):
        self.objectChanged.emit(obj, geometry)

    def set_visible(self, obj: SceneObject, visible: bool, undoable: bool = True):
        if obj.visible == bool(visible):
            return
        if undoable:
            self._push(("visible", obj.id, obj.visible))
        obj.visible = bool(visible)
        self.notify(obj)

    def apply_result(self, source: SceneObject, result, op_label: str, new_object: bool,
                     copy_curves: bool = False) -> SceneObject:
        """Résultat d'une opération (en coordonnées monde) : nouvel(s) objet(s) ou remplacement de la source.

        `result` est un Mesh ou un OpResult (plusieurs maillages, sélection à appliquer).
        """
        meshes = getattr(result, "meshes", None) or [result]
        names = getattr(result, "names", None)
        selection = getattr(result, "selection", None)
        world_curves = [c.copy(source.matrix() if source.has_transform() else None) for c in source.curves]
        self.last_created = []
        with self.labelled(f"{op_label[:1].upper()}{op_label[1:]} · {source.name}"):
            if new_object or len(meshes) > 1:
                with self.group():
                    return self._apply_new(source, meshes, names, selection, op_label, world_curves, copy_curves)
            return self._apply_replace(source, meshes, selection)

    def _apply_new(self, source, meshes, names, selection, op_label, world_curves, copy_curves):
        self._push(("visible", source.id, source.visible))
        source.visible = False  # l'original reste intact dans la liste, masqué pour ne pas se superposer
        self.notify(source)
        last = None
        for i, mesh in enumerate(meshes):
            label = f"{op_label} {names[i]}" if names else op_label
            obj = SceneObject(name=f"{source.name} · {label}", mesh=mesh,
                              color=source.color, opacity=source.opacity)
            if copy_curves:            # par défaut : pas de doublon, les courbes restent sur la source
                obj.curves = [c.copy() for c in world_curves]
            if i == 0 and selection is not None:
                obj.selection = selection
            last = self.add(obj)
            self.last_created.append(obj.id)
        return last

    def _apply_replace(self, source, meshes, selection):
        self._push(("modify", source.id, source.snapshot()))
        source.bake_curves()  # avant set_mesh : le pivot (donc la matrice) change avec le maillage
        source.set_mesh(meshes[0])
        source.reset_transform()
        source.source_brep = None
        source.cad = None              # une opération de maillage fige la pièce CAO (annulable)
        source.selection = selection
        self.notify(source, geometry=True)
        self.curvesChanged.emit(source)
        if selection is not None:
            self.selectionChanged.emit(source)
        return source

    def set_cad(self, obj: SceneObject, cad: dict, shape, mesh, label: str):
        """Nouvel état d'une pièce CAO (arbre recalculé) : une étape d'annulation, placement monde conservé."""
        with self.labelled(label):
            self._push(("modify", obj.id, obj.snapshot()))
            W = obj.matrix()
            obj.set_mesh(mesh)
            rs = obj.rotation @ np.diag(obj.scale)
            obj.translation = W[:3, 3] - obj.pivot + rs @ obj.pivot
            obj.source_brep = shape
            obj.cad = cad
            self.notify(obj, geometry=True)
        return obj

    def bake_transform(self, obj: SceneObject):
        """Intègre la transformation dans le maillage (utile avant export ou opération)."""
        if not obj.has_transform():
            return
        self._push(("modify", obj.id, obj.snapshot()))
        if obj.source_brep is not None:
            from .io import transform_brep
            obj.source_brep = transform_brep(obj.source_brep, obj.matrix())
        if obj.cad is not None:        # l'arbre suit : ses fonctions sont exprimées dans le nouveau repère
            M = obj.matrix()
            cad = _copy_cad(obj.cad)
            if cad.get("base") is not None:
                from .io import transform_brep
                cad["base"] = transform_brep(cad["base"], M)
            for f in cad["features"]:
                old = np.eye(4) if f.get("to_local") is None else np.asarray(f["to_local"], float)
                f["to_local"] = (M @ old).tolist()
            obj.cad = cad
        world = obj.world_mesh()
        obj.bake_curves()
        obj.set_mesh(world)
        obj.reset_transform()
        self.notify(obj, geometry=True)
        self.curvesChanged.emit(obj)

    # ---------------------------------------------------------- annulation / rétablissement
    # Entrées : ("add", id) · ("remove", obj, index) · ("modify", id, snapshot) · ("visible", id, ancien)
    #           · ("group", [entrées]) — une opération = un seul Ctrl+Z, même si elle crée plusieurs objets.
    @contextmanager
    def group(self):
        """Regroupe toutes les modifications faites dans le bloc en UNE étape d'annulation."""
        outer = self._group is None
        if outer:
            self._group = []
        try:
            yield
        finally:
            if outer:
                g, self._group = self._group, None
                if len(g) == 1:
                    self._push(g[0])
                elif g:
                    self._push(("group", g))

    @contextmanager
    def labelled(self, text: str):
        """Nom de l'étape d'annulation créée dans le bloc (affiché dans l'Historique)."""
        outer = self._hint is None
        if outer:
            self._hint = text
        try:
            yield
        finally:
            if outer:
                self._hint = None

    @contextmanager
    def recipe(self, data: dict | None):
        """L'étape créée dans le bloc est rejouable : opération, réglages, objets (Historique › double-clic)."""
        outer = self._recipe is None
        if outer:
            self._recipe = data
        try:
            yield
        finally:
            if outer:
                self._recipe = None

    def step_recipe(self, i: int) -> dict | None:
        return self._undo_meta[i] if 0 <= i < len(self._undo_meta) else None

    def redo_recipes(self) -> list:
        """Recettes des étapes rétablissables, la prochaine en premier."""
        return list(reversed(self._redo_meta))

    def _describe(self, entry) -> str:
        kind = entry[0]
        if kind == "group":
            return self._describe(entry[1][-1]) if entry[1] else "Modification"
        obj = entry[1] if kind == "remove" else self.get(entry[1])
        name = obj.name if obj is not None else "objet"
        return {"add": "Ajout", "remove": "Suppression", "visible": "Visibilité"}.get(kind, "Modification") +             f" · {name}"

    def history(self) -> tuple[list[str], list[str]]:
        """(étapes annulables, de la plus ancienne à la plus récente ; étapes rétablissables, la prochaine
        en premier)."""
        return list(self._undo_lbl), list(reversed(self._redo_lbl))

    def goto(self, n_done: int):
        """Annule ou rétablit jusqu'à n'avoir que `n_done` étapes faites."""
        while len(self._undo) > n_done:
            self.undo()
        while len(self._undo) < n_done and self._redo:
            self.redo()

    def _push(self, entry: tuple):
        if self._group is not None:
            self._group.append(entry)
            return
        self._undo.append(entry)
        self._undo_lbl.append(self._hint or self._describe(entry))
        self._undo_meta.append(self._recipe)
        self._redo.clear()
        self._redo_lbl.clear()
        self._redo_meta.clear()
        self.revision += 1
        self._trim()
        self.historyChanged.emit()

    @staticmethod
    def _entry_meshes(entry, out: dict):
        kind = entry[0]
        if kind == "modify":
            m = entry[2]["mesh"]
            out[id(m)] = m
        elif kind == "remove":
            out[id(entry[1].mesh)] = entry[1].mesh
        elif kind == "group":
            for e in entry[1]:
                Document._entry_meshes(e, out)

    def undo_memory(self) -> int:
        """Octets de maillages gardés uniquement pour l'annulation (pas ceux affichés dans la scène)."""
        live = {id(o.mesh) for o in self.objects}
        held: dict = {}
        for e in self._undo + self._redo:
            self._entry_meshes(e, held)
        return sum(m.vertices.nbytes + m.faces.nbytes for k, m in held.items() if k not in live)

    def _trim(self):
        """Annulations limitées en nombre ET en mémoire (un gros scan × 30 copies saturerait la RAM) ; on garde
        toujours au moins les 3 dernières."""
        n = len(self._undo)
        del self._undo[:-self.UNDO_LIMIT]
        while len(self._undo) > 3 and self.undo_memory() > self.UNDO_MEMORY:
            self._undo.pop(0)
        if len(self._undo) != n:
            del self._undo_lbl[:len(self._undo_lbl) - len(self._undo)]
            del self._undo_meta[:len(self._undo_meta) - len(self._undo)]
            self.historyChanged.emit()

    def push_transform_undo(self, obj: SceneObject, label: str | None = None):
        with self.labelled(label or f"Position / courbes · {obj.name}"):
            self._push(("modify", obj.id, obj.snapshot()))

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def clear_history(self):
        self._undo.clear()
        self._redo.clear()
        self._undo_lbl.clear()
        self._redo_lbl.clear()
        self._undo_meta.clear()
        self._redo_meta.clear()
        self.historyChanged.emit()

    def _apply(self, entry):
        """Applique une entrée et renvoie l'entrée inverse."""
        kind = entry[0]
        if kind == "group":
            return ("group", [self._apply(e) for e in reversed(entry[1])])
        if kind == "add":
            obj = self.get(entry[1])
            if obj is None:
                return ("group", [])
            idx = self.objects.index(obj)
            self.remove(obj, undoable=False)
            return ("remove", obj, idx)
        if kind == "remove":
            _, obj, idx = entry
            self.objects.insert(min(idx, len(self.objects)), obj)
            self.objectAdded.emit(obj)
            self.set_active(obj)
            return ("add", obj.id)
        if kind == "visible":
            obj = self.get(entry[1])
            if obj is None:
                return ("group", [])
            old = obj.visible
            obj.visible = entry[2]
            self.notify(obj)
            return ("visible", obj.id, old)
        if kind == "modify":
            obj = self.get(entry[1])
            if obj is None:
                return ("group", [])
            cur = obj.snapshot()
            obj.restore(entry[2])
            if self.active_curve is not None and all(c.id != self.active_curve.id for c in obj.curves):
                self.active_curve = None
            elif self.active_curve is not None:
                self.active_curve = next(c for c in obj.curves if c.id == self.active_curve.id)
            self.notify(obj, geometry=True)
            self.curvesChanged.emit(obj)
            self.set_active(obj)
            return ("modify", obj.id, cur)
        return ("group", [])

    def undo(self):
        if not self._undo:
            return
        self._redo.append(self._apply(self._undo.pop()))
        self._redo_lbl.append(self._undo_lbl.pop() if self._undo_lbl else "Modification")
        self._redo_meta.append(self._undo_meta.pop() if self._undo_meta else None)
        self.revision += 1
        self.historyChanged.emit()

    def redo(self):
        if not self._redo:
            return
        self._undo.append(self._apply(self._redo.pop()))
        self._undo_lbl.append(self._redo_lbl.pop() if self._redo_lbl else "Modification")
        self._undo_meta.append(self._redo_meta.pop() if self._redo_meta else None)
        self.revision += 1
        self._trim()
        self.historyChanged.emit()

    # ---------------------------------------------------------- courbes
    def owner_of(self, curve: Curve | None) -> SceneObject | None:
        if curve is None:
            return None
        return next((o for o in self.objects if any(c is curve for c in o.curves)), None)

    def new_curve(self, obj: SceneObject) -> Curve:
        self.push_transform_undo(obj)
        names = {c.name for c in obj.curves}
        i = 1
        while f"Courbe {i}" in names:
            i += 1
        c = Curve(f"Courbe {i}")
        obj.curves.append(c)
        self.active_curve = c
        self.curvesChanged.emit(obj)
        return c

    def delete_curve(self, obj: SceneObject, curve: Curve):
        if curve in obj.curves:
            self.push_transform_undo(obj)
            obj.curves.remove(curve)
            if self.active_curve is curve:
                self.active_curve = None
            self.curvesChanged.emit(obj)

    def set_active_curve(self, curve: Curve | None):
        self.active_curve = curve
        owner = self.owner_of(curve)
        if owner is not None:
            self.curvesChanged.emit(owner)
        elif self.active is not None:
            self.curvesChanged.emit(self.active)
