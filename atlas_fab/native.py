"""Algorithmes maison critiques.

Chaque fonction a une implémentation numpy de référence. Si le module C++ `atlas_native`
(dossier native/) est compilé, sa version remplace automatiquement celle-ci.
"""
from __future__ import annotations

import numpy as np

try:  # module C++ (nanobind), optionnel
    import atlas_native as _cpp  # type: ignore
except ImportError:
    _cpp = None

HAS_NATIVE = _cpp is not None


def weld_vertices(vertices: np.ndarray, faces: np.ndarray, tol: float = 1e-6):
    """Fusionne les sommets distants de moins de `tol` et supprime les triangles dégénérés."""
    if _cpp is not None and hasattr(_cpp, "weld_vertices"):
        return _cpp.weld_vertices(vertices, faces, tol)
    if len(vertices) == 0:
        return vertices, faces
    keys = np.round(vertices / tol).astype(np.int64)
    _, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    new_v = vertices[first]
    new_f = inverse.reshape(-1)[faces]
    ok = (new_f[:, 0] != new_f[:, 1]) & (new_f[:, 1] != new_f[:, 2]) & (new_f[:, 0] != new_f[:, 2])
    return new_v, new_f[ok]
