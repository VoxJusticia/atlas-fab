"""Pièces de référence communes aux tests (générées par le code : aucun fichier à fournir)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from atlas_fab.core.mesh import Mesh  # noqa: E402


def _qt():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="session", autouse=True)
def qt_app():
    """Les signaux du Document sont des signaux Qt : une application Qt doit exister."""
    return _qt()


def tri(t) -> Mesh:
    return Mesh(np.asarray(t.vertices, float), np.asarray(t.faces, np.int64))


@pytest.fixture(scope="session")
def box():
    import trimesh
    return tri(trimesh.creation.box((40, 30, 20)))


@pytest.fixture(scope="session")
def cylinder():
    import trimesh
    return tri(trimesh.creation.cylinder(6, 60, sections=128))


@pytest.fixture(scope="session")
def sphere():
    import trimesh
    return tri(trimesh.creation.icosphere(5, 10))


@pytest.fixture(scope="session")
def fillet_part(tmp_path_factory):
    """Pièce CAO : bloc 80×50×15 percé Ø16 (congé r2 au bord), bossage Ø20 (congé r2 au pied, r1,5 en tête).

    Renvoie (maillage, volume CAO exact). Formes attendues : 7 plans, 2 cylindres, 3 tores."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    from atlas_fab.core import io

    blk = BRepPrimAPI_MakeBox(gp_Pnt(-40, -25, 0), 80, 50, 15).Shape()
    part = BRepAlgoAPI_Cut(blk, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-15, 0, -1), gp_Dir(0, 0, 1)), 8, 20).Shape()).Shape()
    part = BRepAlgoAPI_Fuse(part, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20, 0, 15), gp_Dir(0, 0, 1)), 10, 10).Shape()).Shape()
    fil = BRepFilletAPI_MakeFillet(part)
    e = TopExp_Explorer(part, TopAbs_EDGE)
    seen = set()
    while e.More():
        ed = TopoDS.Edge_s(e.Current()) if hasattr(TopoDS, "Edge_s") else TopoDS.Edge(e.Current())
        c = BRepAdaptor_Curve(ed)
        if c.GetType() == GeomAbs_Circle:
            z = c.Value(c.FirstParameter()).Z()
            r = c.Circle().Radius()
            k = (round(z, 3), round(r, 3), round(c.Circle().Location().X(), 1))
            if k not in seen:
                seen.add(k)
                if abs(z - 15) < 1e-6 and abs(r - 8) < 1e-6:
                    fil.Add(2.0, ed)
                elif abs(z - 15) < 1e-6 and abs(r - 10) < 1e-6:
                    fil.Add(2.0, ed)
                elif abs(z - 25) < 1e-6:
                    fil.Add(1.5, ed)
        e.Next()
    part = fil.Shape()
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(part, g)
    BRepMesh_IncrementalMesh(part, 0.005, False, 0.1, True)
    p = tmp_path_factory.mktemp("cad") / "fillet_part.step"
    io.save(p, Mesh(np.zeros((3, 3)), np.array([[0, 1, 2]])), part)
    mesh, _ = io.load_step(p)
    return mesh, g.Mass()


def noisy(mesh: Mesh, sigma: float, seed: int = 1) -> Mesh:
    return Mesh(mesh.vertices + np.random.default_rng(seed).normal(0, sigma, mesh.vertices.shape), mesh.faces)
