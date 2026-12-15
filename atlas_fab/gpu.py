"""Calcul GPU (CUDA via CuPy) pour les traitements voxel / champs de distance, avec repli CPU.

Mesures sur la machine de développement (RTX 5050 Laptop vs Core Ultra 7, 16 cœurs), grille 256³ :
    distance euclidienne (EDT)   GPU 9 ms   / CPU 5 700 ms
    flou gaussien 3D             GPU 8 ms   / CPU   500 ms
Les recherches de plus proche voisin restent sur CPU (arbre KD), plus rapide que la force brute GPU.

Toutes les fonctions prennent et renvoient des tableaux numpy : l'appelant n'a pas à savoir où
le calcul a eu lieu. La première utilisation d'un noyau le compile (0,5–3 s), d'où `warm_up()`.
"""
from __future__ import annotations

import os
import threading
import warnings

import numpy as np

_cp = None
_gnd = None
NAME = None
ERROR = None

if os.environ.get("ATLAS_NO_GPU") != "1":
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import cupy as _cp  # type: ignore
            import cupyx.scipy.ndimage as _gnd  # type: ignore
        if _cp.cuda.runtime.getDeviceCount() < 1:
            raise RuntimeError("aucun GPU CUDA")
        NAME = _cp.cuda.runtime.getDeviceProperties(0)["name"].decode(errors="replace")
    except Exception as exc:  # pas de GPU, pas de pilote, pas de CuPy : on reste sur CPU
        _cp, _gnd, ERROR = None, None, str(exc)

AVAILABLE = _cp is not None
_lock = threading.Lock()  # un seul calcul GPU à la fois (mémoire limitée)


def _free_bytes() -> int:
    return int(_cp.cuda.Device(0).mem_info[0]) if AVAILABLE else 0


def _fits(*shapes, dtype=np.float32, factor: float = 4.0) -> bool:
    need = sum(int(np.prod(s)) for s in shapes) * np.dtype(dtype).itemsize * factor
    return AVAILABLE and need < 0.8 * _free_bytes()


def distance_transform(mask: np.ndarray, sampling=1.0) -> np.ndarray:
    """Distance de chaque voxel False au voxel True le plus proche (comme scipy.ndimage.distance_transform_edt)."""
    if _fits(mask.shape):
        with _lock:
            out = _gnd.distance_transform_edt(_cp.asarray(mask), sampling=sampling)
            res = _cp.asnumpy(out).astype(np.float32)
            _cp.get_default_memory_pool().free_all_blocks()
            return res
    from scipy import ndimage
    return ndimage.distance_transform_edt(mask, sampling=sampling).astype(np.float32)


def signed_distance(inside: np.ndarray, voxel: float) -> np.ndarray:
    """Champ de distance signé (négatif à l'intérieur) à partir d'une grille booléenne."""
    outside_d = distance_transform(~inside, sampling=voxel)
    inside_d = distance_transform(inside, sampling=voxel)
    return outside_d - inside_d


def gaussian(volume: np.ndarray, sigma: float) -> np.ndarray:
    if _fits(volume.shape, factor=3.0):
        with _lock:
            out = _cp.asnumpy(_gnd.gaussian_filter(_cp.asarray(volume, dtype=_cp.float32), sigma))
            _cp.get_default_memory_pool().free_all_blocks()
            return out
    from scipy import ndimage
    return ndimage.gaussian_filter(volume.astype(np.float32), sigma)


def warm_up():
    """Compile les noyaux en arrière-plan au démarrage pour que le premier vrai calcul soit instantané."""
    if not AVAILABLE:
        return

    def run():
        try:
            m = np.zeros((32, 32, 32), bool)
            m[8:24, 8:24, 8:24] = True
            signed_distance(m, 1.0)
            gaussian(m.astype(np.float32), 1.0)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True, name="atlas-gpu-warmup").start()


def status() -> str:
    return f"GPU : {NAME}" if AVAILABLE else "GPU : non utilisé (calcul sur CPU)"
