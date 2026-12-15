"""Conversion maillage → STEP dans un processus séparé.

OpenCASCADE peut planter (violation d'accès) sur un maillage difficile : dans le processus d'Atlas-Fab, cela
fermerait l'appli et ferait perdre le travail. Ici, seul ce processus meurt ; Atlas-Fab affiche une erreur.

    python -m atlas_fab.core.step_worker entree.npz sortie.step params.json     → écrit params.json.out
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import numpy as np

from .mesh import Mesh


def convert(mesh: Mesh, path: str, mode: int, sharp: float = 30.0, fit_tol: float | None = None) -> str:
    """Conversion dans CE processus (appelée par le processus séparé). Renvoie le rapport texte."""
    from . import io
    from . import step_export as se
    report = ""
    b = None
    if mode == 1:
        b = se.unify_planes(mesh)
        report = f"{se.count_faces(b)} faces"
    elif mode == 2:
        b, report = se.to_bspline_shape(mesh, sharp)
    elif mode == 3:
        try:
            b, report = se.to_bspline_shape(mesh, sharp, primitives=True, fit_tol=fit_tol)
        except ValueError as exc:      # pièce organique : pas de formes simples → B-spline
            b, report = se.to_bspline_shape(mesh, sharp)
            report = f"{str(exc).split(' :')[0]} → surfaces B-spline · {report}"
    io.save(path, mesh, b)
    return report


def _python() -> str:
    """Interpréteur du venv (pas Atlas.exe, le lanceur, qui relancerait l'appli)."""
    exe = Path(sys.executable)
    for cand in (Path(sys.prefix) / "Scripts" / "python.exe", exe.with_name("python.exe"),
                 Path(sys.prefix) / "bin" / "python3", exe):
        if cand.exists() and cand.name.lower() != "atlas.exe":
            return str(cand)
    return str(exe)


def convert_isolated(mesh: Mesh, path: str, mode: int, sharp: float = 30.0, fit_tol: float | None = None,
                     timeout: float | None = None) -> str:
    """Lance la conversion dans un processus à part ; RuntimeError (message clair) si elle échoue ou plante."""
    with tempfile.TemporaryDirectory(prefix="atlas_step_") as tmp:
        tmp = Path(tmp)
        np.savez(tmp / "mesh.npz", vertices=mesh.vertices, faces=mesh.faces)
        prm = tmp / "params.json"
        prm.write_text(json.dumps({"mode": mode, "sharp": sharp, "fit_tol": fit_tol}), encoding="utf-8")
        root = str(Path(__file__).resolve().parents[2])
        env = dict(os.environ, PYTHONPATH=root + os.pathsep + os.environ.get("PYTHONPATH", ""),
                   PYTHONIOENCODING="utf-8")
        flags = 0x08000000 if sys.platform == "win32" else 0        # CREATE_NO_WINDOW
        import time
        from .cancel import Cancelled, cancelled
        r = subprocess.Popen([_python(), "-m", "atlas_fab.core.step_worker", str(tmp / "mesh.npz"), str(path), str(prm)],
                             cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", creationflags=flags)
        t_end = time.monotonic() + timeout if timeout else float("inf")
        while True:
            try:
                _, err = r.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if cancelled():            # bouton « Arrêter » : le processus de conversion est tué net
                    r.kill()
                    r.communicate()
                    raise Cancelled() from None
                if time.monotonic() > t_end:
                    r.kill()
                    r.communicate()
                    raise RuntimeError("La conversion STEP a dépassé le temps maximal et a été arrêtée.") from None
        out = prm.with_suffix(".json.out")
        res = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        if res and "report" in res:
            return res["report"]
        if res and "error" in res:
            raise RuntimeError(f"Conversion STEP impossible : {res['error']}")
        code = r.returncode
        raise RuntimeError(
            "La conversion STEP a planté dans OpenCASCADE (le moteur de CAO), code "
            f"{code & 0xFFFFFFFF:#x}. Atlas-Fab n'est pas touché et votre travail est intact.\n\n"
            "Essayez un autre mode (« Facettes » marche toujours), une autre tolérance, ou simplifiez "
            "d'abord le maillage." + (f"\n\n{err[-1500:]}" if err and err.strip() else ""))


def main(argv):
    npz, path, prm = argv[1:4]
    p = json.loads(Path(prm).read_text(encoding="utf-8"))
    out = Path(prm).with_suffix(".json.out")
    try:
        d = np.load(npz)
        report = convert(Mesh(d["vertices"], d["faces"]), path, int(p["mode"]), float(p["sharp"]), p.get("fit_tol"))
        out.write_text(json.dumps({"report": report}), encoding="utf-8")
        return 0
    except Exception as exc:  # noqa: BLE001
        out.write_text(json.dumps({"error": f"{type(exc).__name__}: {exc}", "tb": traceback.format_exc()}),
                       encoding="utf-8")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
