"""Fichiers (STL, STEP, projet), diagnostic / réparation, arrêt des calculs, journal."""
import threading

import numpy as np
import pytest

from atlas_fab.core.mesh import Mesh


def test_stl_roundtrip(box, tmp_path):
    from atlas_fab.core import io
    p = tmp_path / "b.stl"
    io.save(p, box)
    m, _ = io.load(p)
    assert m.n_faces == box.n_faces and abs(m.volume() - box.volume()) < 1e-3


def test_step_roundtrip(box, tmp_path):
    from atlas_fab.core import io
    p = tmp_path / "b.step"
    io.save(p, box)
    m, brep = io.load(p)
    assert brep is not None and abs(m.volume() - box.volume()) / box.volume() < 1e-3


def test_project_roundtrip(box, cylinder, tmp_path):
    from atlas_fab.core import project
    from atlas_fab.core.document import SceneObject
    a = SceneObject(name="bloc", mesh=box, color="#123456")
    b = SceneObject(name="axe", mesh=cylinder, visible=False)
    b.translation = np.array([1.0, 2.0, 3.0])
    p = tmp_path / "t.atlas"
    project.save(p, [a, b], b, {})
    objs, active, _ = project.load(p)
    assert [o.name for o in objs] == ["bloc", "axe"] and active == 1
    assert objs[0].color == "#123456" and not objs[1].visible
    assert np.allclose(objs[1].translation, [1, 2, 3])
    assert np.allclose(objs[0].mesh.vertices, box.vertices) and np.array_equal(objs[1].mesh.faces, cylinder.faces)


def test_diagnose_and_repair_hole(sphere):
    from atlas_fab.core import diagnostics as dg
    holed = Mesh(sphere.vertices, sphere.faces[5:])
    rep = dg.diagnose(holed, intersections=False)
    assert rep.problems() >= 1
    fixed, _ = dg.repair_all(holed)
    assert fixed.boundary_edge_count() == 0
    assert dg.diagnose(fixed, intersections=False).problems() == 0


def test_checkpoint_stops_segmentation(fillet_part):
    from atlas_fab.core import cancel, primitives as pm
    ev = threading.Event()
    ev.set()
    cancel.set_token(ev)
    try:
        with pytest.raises(cancel.Cancelled):
            pm.segment_primitives(fillet_part[0], 0.02)
    finally:
        cancel.set_token(None)


def test_log_file(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from atlas_fab import log as L
    monkeypatch.setattr(L.setup, "done", False, raising=False)
    path = L.setup("test")
    L.log.info("message de test")
    for h in L.log.handlers:
        h.flush()
    assert path is not None and "message de test" in path.read_text(encoding="utf-8")
    for h in list(L.log.handlers):           # ne pas laisser le fichier ouvert dans tmp_path
        if hasattr(h, "baseFilename"):
            h.close()
            L.log.removeHandler(h)
