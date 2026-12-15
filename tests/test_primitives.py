"""Reconnaissance des formes : pièce CAO propre et bruitée (scan)."""
import pytest

from atlas_fab.core import primitives as pm
from conftest import noisy


def _kinds(prims):
    out = {}
    for p in prims:
        if p is not None:
            out[p.kind] = out.get(p.kind, 0) + 1
    return out


@pytest.mark.parametrize("sigma", [0.0, 0.01])
def test_fillet_part(fillet_part, sigma):
    mesh, _ = fillet_part
    m = noisy(mesh, sigma) if sigma else mesh
    lab, prims = pm.segment_primitives(m, max(0.02, 5 * sigma))
    assert _kinds(prims) == {"plane": 7, "cylinder": 2, "torus": 3}
    radii = sorted(round(p.radius, 3) for p in prims if p is not None and p.kind == "cylinder")
    assert radii == [8.0, 10.0]
    minors = sorted(round(p.minor, 3) for p in prims if p is not None and p.kind == "torus")
    assert minors == [1.5, 2.0, 2.0]


def test_noisy_002_close(fillet_part):
    """Bruit 0,02 mm : au plus 2 zones de trop, les 3 congés toujours trouvés."""
    mesh, _ = fillet_part
    lab, prims = pm.segment_primitives(noisy(mesh, 0.02), 0.1)
    k = _kinds(prims)
    assert k.get("torus") == 3
    assert sum(k.values()) <= 12 + 2


def test_organic_aborts_early(sphere):
    """Une surface organique (ici : sphère bosselée) lève OrganicShape dès max_zones dépassé."""
    import numpy as np
    from atlas_fab.core.mesh import Mesh
    v = sphere.vertices
    bumps = 1 + 0.08 * np.sin(5 * v[:, 0]) * np.cos(4 * v[:, 1]) * np.sin(3 * v[:, 2])
    lumpy = Mesh(v * bumps[:, None], sphere.faces)
    with pytest.raises(pm.OrganicShape):
        pm.segment_primitives(lumpy, 0.005, max_zones=20)
