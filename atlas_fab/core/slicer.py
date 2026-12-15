"""Ouverture dans un trancheur (PrusaSlicer par défaut) : les supports, le tranchage et l'envoi à
l'imprimante y sont faits bien mieux qu'Atlas-Fab ne le ferait. On exporte les objets en 3MF (unité et couleurs
gardées) dans un dossier temporaire, puis on lance le trancheur avec ce fichier."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from glob import glob
from pathlib import Path

# (nom, motifs de chemins Windows) — le premier trouvé est proposé par défaut
CANDIDATES = [
    ("PrusaSlicer", [r"{pf}\Prusa3D\PrusaSlicer\prusa-slicer.exe", r"{pf}\Prusa3D\PrusaSlicer*\prusa-slicer.exe",
                     r"{pf}\PrusaSlicer*\prusa-slicer.exe"]),
    ("OrcaSlicer", [r"{pf}\OrcaSlicer\orca-slicer.exe"]),
    ("Bambu Studio", [r"{pf}\Bambu Studio\bambu-studio.exe"]),
    ("SuperSlicer", [r"{pf}\SuperSlicer*\superslicer.exe"]),
    ("UltiMaker Cura", [r"{pf}\UltiMaker Cura*\UltiMaker-Cura.exe", r"{pf}\Ultimaker Cura*\Ultimaker-Cura.exe"]),
]
PATH_NAMES = {"prusa-slicer": "PrusaSlicer", "orca-slicer": "OrcaSlicer", "bambu-studio": "Bambu Studio"}


def find_all() -> list[tuple[str, str]]:
    out, seen = [], set()
    roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA")]
    roots = [r for r in dict.fromkeys(roots) if r]
    if sys.platform == "win32":
        for name, pats in CANDIDATES:
            for pf in roots:
                for pat in pats:
                    for path in sorted(glob(pat.format(pf=pf)), reverse=True):
                        key = os.path.normcase(path)
                        if key not in seen:
                            seen.add(key)
                            out.append((name, path))
    for exe, name in PATH_NAMES.items():
        p = shutil.which(exe)
        if p and os.path.normcase(p) not in seen:
            seen.add(os.path.normcase(p))
            out.append((name, p))
    if sys.platform == "darwin":
        for app, name in (("PrusaSlicer.app", "PrusaSlicer"), ("OrcaSlicer.app", "OrcaSlicer")):
            p = Path("/Applications") / app
            if p.exists():
                out.append((name, str(p)))
    return out


def default_slicer(setting: str = "") -> str | None:
    if setting and Path(setting).exists():
        return setting
    found = find_all()
    return found[0][1] if found else None


def slicer_name(path: str) -> str:
    stem = Path(path).stem.lower()
    for name, _ in CANDIDATES:
        if name.lower().replace(" ", "") in stem.replace("-", "").replace(" ", ""):
            return name
    return PATH_NAMES.get(stem, Path(path).stem)


def export_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "Atlas" / "trancheur"
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.3mf"):              # ménage : fichiers de plus de 2 jours
        try:
            if time.time() - old.stat().st_mtime > 2 * 86400:
                old.unlink()
        except OSError:
            pass
    return d


def write_3mf(parts, name: str) -> Path:
    from .io import save_parts
    safe = "".join(c if c.isalnum() or c in " -_." else "_" for c in name).strip() or "atlas"
    path = export_dir() / f"{safe}.3mf"
    save_parts(str(path), parts)
    return path


def launch(exe: str, files) -> subprocess.Popen | None:
    files = [str(f) for f in files]
    if sys.platform == "darwin" and exe.endswith(".app"):
        return subprocess.Popen(["open", "-a", exe] + files)
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen([exe] + files, creationflags=flags, close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
