"""Annuler / Rétablir, opérations groupées, limite mémoire."""
import numpy as np

from atlas_fab.core.document import Document, SceneObject
from atlas_fab.core.mesh import Mesh


def _obj(mesh, name="pièce"):
    return SceneObject(name=name, mesh=mesh)


def test_add_undo_redo(box):
    d = Document()
    o = d.add(_obj(box))
    assert d.objects == [o]
    d.undo()
    assert d.objects == [] and d.can_redo()
    d.redo()
    assert d.objects == [o] and not d.can_redo()


def test_modify_undo_redo(box, cylinder):
    d = Document()
    o = d.add(_obj(box))
    d.apply_result(o, cylinder, "op", new_object=False)
    assert o.mesh is cylinder
    d.undo()
    assert o.mesh is box
    d.redo()
    assert o.mesh is cylinder


def test_new_object_is_one_step(box, cylinder):
    """Une opération « nouvel objet » masque la source et crée le résultat : un seul Ctrl+Z défait tout."""
    d = Document()
    o = d.add(_obj(box))
    r = d.apply_result(o, cylinder, "op", new_object=True)
    assert not o.visible and r in d.objects
    d.undo()
    assert o.visible and r not in d.objects
    d.redo()
    assert not o.visible and r in d.objects


def test_new_action_clears_redo(box, cylinder):
    d = Document()
    o = d.add(_obj(box))
    d.apply_result(o, cylinder, "op", new_object=False)
    d.undo()
    assert d.can_redo()
    d.apply_result(o, cylinder, "op2", new_object=False)
    assert not d.can_redo()


def test_remove_undo(box):
    d = Document()
    a = d.add(_obj(box, "a"))
    b = d.add(_obj(box, "b"))
    d.remove(a)
    d.undo()
    assert d.objects == [a, b]


def test_undo_memory_limit(box):
    """Les maillages gardés pour l'annulation ne dépassent pas la limite (au moins 3 étapes conservées)."""
    d = Document()
    d.UNDO_MEMORY = 3 * (box.vertices.nbytes + box.faces.nbytes) * 50   # ≈ 3,5 gros maillages
    o = d.add(_obj(box))
    big = Mesh(np.repeat(box.vertices, 50, 0), np.repeat(box.faces, 50, 0))
    for _ in range(12):
        d.apply_result(o, Mesh(big.vertices.copy(), big.faces.copy()), "op", new_object=False)
    assert 3 <= len(d._undo) < 12
    assert d.undo_memory() <= d.UNDO_MEMORY


def test_revision_changes(box):
    d = Document()
    r0 = d.revision
    o = d.add(_obj(box))
    r1 = d.revision
    d.undo()
    assert r0 < r1 < d.revision
