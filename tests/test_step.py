"""Export STEP : formes exactes, garde-fou, conversion isolée et arrêt."""
import threading
import time

import pytest

from atlas_fab.core import step_export as se
from conftest import noisy


def _volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g.Mass()


def test_exact_step_fillet_part(fillet_part):
    from OCP.BRepCheck import BRepCheck_Analyzer
    mesh, vref = fillet_part
    sh, rep = se.to_bspline_shape(mesh, 30.0, primitives=True, fit_tol=0.02)
    assert BRepCheck_Analyzer(sh).IsValid()
    assert abs(_volume(sh) - vref) / vref < 1e-4
    assert "3 tores" in rep and "0 B-spline" in rep


def test_exact_step_on_light_scan_noise(fillet_part):
    """Bruit de scan léger (σ 0,01 mm) : formes exactes réussies — la coupe d'un anneau de congé en deux suit
    la surface exacte (avant : sa trace s'enroulait autour du tore et retournait tout le bossage)."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    mesh, vref = fillet_part
    sh, rep = se.to_bspline_shape(noisy(mesh, 0.01), 30.0, primitives=True, fit_tol=0.05)
    assert BRepCheck_Analyzer(sh).IsValid()
    assert abs(_volume(sh) - vref) / vref < 0.005
    assert "3 tores" in rep and "0 B-spline" in rep


@pytest.mark.parametrize("sigma,ftol", [(0.01, 0.05), (0.03, 0.12)])
def test_exact_step_never_writes_invalid_solid(fillet_part, sigma, ftol):
    """Scan bruité : soit un solide valide au bon volume, soit ValueError (→ repli B-spline), jamais faux."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    mesh, vref = fillet_part
    try:
        sh, _ = se.to_bspline_shape(noisy(mesh, sigma), 30.0, primitives=True, fit_tol=ftol)
    except ValueError:
        return
    assert BRepCheck_Analyzer(sh).IsValid()
    assert abs(_volume(sh) - vref) / vref < 0.02


def test_isolated_conversion(box, tmp_path):
    from atlas_fab.core.step_worker import convert_isolated
    p = tmp_path / "box.step"
    convert_isolated(box, p, 2, 30.0, 0.02)
    assert p.exists() and p.stat().st_size > 1000


def test_isolated_conversion_can_be_stopped(fillet_part, tmp_path):
    """Bouton « Arrêter » : le processus de conversion est tué, Cancelled levée en moins de 3 s."""
    from atlas_fab.core import cancel
    from atlas_fab.core.step_worker import convert_isolated
    mesh, _ = fillet_part
    ev = threading.Event()
    threading.Timer(0.5, ev.set).start()
    cancel.set_token(ev)
    t = time.time()
    try:
        with pytest.raises(cancel.Cancelled):
            convert_isolated(noisy(mesh, 0.05), tmp_path / "x.step", 1, 30.0, 0.25)
    finally:
        cancel.set_token(None)
    assert time.time() - t < 3.0
