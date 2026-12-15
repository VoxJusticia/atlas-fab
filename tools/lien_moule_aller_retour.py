"""Essai réel du lien Atlas-Fab ⇄ Morpheus (ex-Moule manchon) (aller-retour), avec captures des deux fenêtres.

    .venv\\Scripts\\python.exe tools\\lien_moule_aller_retour.py [dossier_de_pieces_moule] [dossier_captures]

1. Aller : un cylindre fermé est écrit en STL temporaire par atlas_fab.integrations.moule (comme le menu
   « Envoyer vers Moule manchon… ») et Moule manchon est lancé avec ce fichier ; on attend sa fenêtre,
   on la capture, on la ferme.
2. Retour : avec le code de Morpheus (morpheus.liens, dans son propre Python), on lit la fiche
   LiensApplis d'Atlas-Fab et on lui envoie les pièces (moule_moignon / moule_final_A / B / liner .stl du
   dossier donné, ou 4 pièces d'essai générées) ; on attend la fenêtre d'Atlas-Fab et la fin des imports dans
   son journal, on la capture, on la ferme.
Rien n'est laissé derrière : réglages QSettings d'Atlas-Fab remis à l'identique, fichiers de récupération de
la session d'essai supprimés, fichiers temporaires effacés.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import trimesh  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402

from atlas_fab.core.mesh import Mesh  # noqa: E402
from atlas_fab.integrations import moule as L  # noqa: E402

U = ctypes.windll.user32
G = ctypes.windll.gdi32
U.SetProcessDPIAware()          # vraies dimensions des fenêtres (écran mis à l'échelle)
PIECES = ("moule_moignon", "moule_final_A", "moule_final_B", "liner")


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------------------------- fenêtres Windows
def windows():
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        if U.IsWindowVisible(h):
            n = U.GetWindowTextLengthW(h)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                U.GetWindowTextW(h, buf, n + 1)
                pid = wt.DWORD()
                U.GetWindowThreadProcessId(h, ctypes.byref(pid))
                out.append((h, pid.value, buf.value))
        return True
    U.EnumWindows(cb, 0)
    return out


def wait_window(pred, timeout):
    t = time.time()
    while time.time() - t < timeout:
        for w in windows():
            if pred(w):
                return w
        time.sleep(0.5)
    return None


def capture(hwnd, path):
    """Capture d'une seule fenêtre (PrintWindow, y compris le rendu OpenGL), sans le reste de l'écran."""
    from PIL import Image
    if U.IsIconic(hwnd):
        U.ShowWindow(hwnd, 3)                   # SW_MAXIMIZE : fenêtre ouverte en arrière-plan ou réduite
        time.sleep(2)
    r = wt.RECT()
    U.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    hdc = U.GetWindowDC(hwnd)
    mdc = G.CreateCompatibleDC(hdc)
    bmp = G.CreateCompatibleBitmap(hdc, w, h)
    G.SelectObject(mdc, bmp)
    U.PrintWindow(hwnd, mdc, 2)                 # PW_RENDERFULLCONTENT

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                    ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                    ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                    ("biClrImportant", wt.DWORD)]
    bi = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    G.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    G.DeleteObject(bmp)
    G.DeleteDC(mdc)
    U.ReleaseDC(hwnd, hdc)
    Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).save(path)
    return path


def kill(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


# ---------------------------------------------------------------------------------- état à restaurer
def settings_snapshot():
    s = QSettings("Atlas", "Atlas")
    s.sync()
    return {k: s.value(k) for k in s.allKeys()}


def settings_restore(before):
    s = QSettings("Atlas", "Atlas")
    s.sync()
    for k in s.allKeys():
        if k not in before:
            s.remove(k)
    for k, v in before.items():
        if s.value(k) != v:
            s.setValue(k, v)
    s.sync()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    pieces_dir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    shots = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.gettempdir()) / "atlas_moule_essai"
    shots.mkdir(parents=True, exist_ok=True)
    recovery = Path(os.environ["LOCALAPPDATA"]) / "Atlas" / "recovery"
    rec_before = set(recovery.glob("*")) if recovery.exists() else set()
    st_before = settings_snapshot()
    log = Path(os.environ["LOCALAPPDATA"]) / "Atlas" / "logs" / "atlas_fab.log"
    log_pos = log.stat().st_size if log.exists() else 0
    work = Path(tempfile.mkdtemp(prefix="atlas_moule_"))
    ok = True
    started = []                               # processus lancés par l'essai : tous fermés à la fin
    try:
        # ------------------------------------------------------------------ 1. Atlas-Fab → Moule manchon
        say("ALLER : Atlas-Fab → Morpheus (Moule manchon)")
        card = L.register_atlas()
        say("  fiche d'Atlas-Fab déposée :", card)
        found = L.find_moule(None)
        if found is None:
            raise SystemExit("Morpheus (Moule manchon) introuvable")
        cmd, cwd, app = found
        title = f"{'Moule de manchon' if app == 'Moule manchon' else app} — v"
        pkg = L.package_in(cwd) or "morpheus"
        say(f"  {app} trouvé :", " ".join(cmd[1:]) if len(cmd) > 1 else cmd[0], "| dossier", Path(cwd).name)
        cyl = trimesh.creation.cylinder(radius=45, height=180, sections=96)
        stl = L.export_temp("essai_aller_retour", Mesh(np.asarray(cyl.vertices, float), np.asarray(cyl.faces)))
        say("  STL temporaire :", stl.name, f"({stl.stat().st_size} octets)")
        before_m = {pid for _, pid, t in windows() if t.startswith(title)}
        t0 = time.time()
        p = L.launch(cmd, cwd, [stl])
        started.append(p.pid)
        # le python.exe d'un venv relance le vrai Python dans un processus enfant : fenêtre cherchée par titre
        w = wait_window(lambda w: w[2].startswith(title) and w[1] not in before_m, 120)
        if w is None:
            ok = False
            say(f"  ÉCHEC : pas de fenêtre {app}")
        else:
            started.append(w[1])
            say(f"  fenêtre « {w[2]} » ouverte en {time.time() - t0:.1f} s")
            time.sleep(10)                    # chargement du STL et premier rendu
            say("  capture :", capture(w[0], shots / "aller_moule_manchon.png"))
            mc = L.moule_card()
            say(f"  fiche {app} remise à jour à ce lancement :", bool(mc and mc.get("maj", 0) >= t0 - 1))
            kill(w[1])

        # ------------------------------------------------------------------ 2. Moule manchon → Atlas-Fab
        say(f"RETOUR : {app} → Atlas-Fab")
        if pieces_dir is None:
            for i, k in enumerate(PIECES):
                trimesh.creation.box((40 + 10 * i, 30, 20)).apply_translation((90 * i, 0, 0)).export(
                    work / f"{k}.stl")
            pieces_dir = work
        moule_py = Path(cmd[0]).with_name("python.exe") if Path(cmd[0]).name.lower() == "pythonw.exe" else Path(cmd[0])
        code = (f"import sys; from {pkg} import liens; from pathlib import Path; "
                "d = Path(sys.argv[1]); f = [d / f'{k}.stl' for k in sys.argv[2:] if (d / f'{k}.stl').exists()]; "
                "a = [x for x in liens.autres('.stl') if x['id'] == 'atlas-fab']; "
                f"print('fiche Atlas-Fab vue par {app} :', bool(a), '|', len(f), 'pièce(s)'); "
                "liens.envoyer(a[0], f)")
        before = {pid for _, pid, t in windows() if " — Atlas-Fab " in t}
        t0 = time.time()
        r = subprocess.run([str(moule_py), "-c", code, str(pieces_dir), *PIECES], cwd=cwd, capture_output=True, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                           text=True, encoding="utf-8", errors="replace")
        say("  ", ((r.stdout or "") + (r.stderr or "")).strip())
        w = wait_window(lambda w: " — Atlas-Fab " in w[2] and w[1] not in before, 120)
        if w is None:
            ok = False
            say("  ÉCHEC : pas de fenêtre Atlas-Fab")
        else:
            started.append(w[1])
            say(f"  fenêtre Atlas-Fab ouverte en {time.time() - t0:.1f} s")
            names = [f"Import de {k}.stl" for k in PIECES if (pieces_dir / f"{k}.stl").exists()]
            t1 = time.time()
            txt = ""
            while time.time() - t1 < 180:
                txt = log.read_bytes()[log_pos:].decode("utf-8", "replace") if log.exists() else ""
                if all(n in txt for n in names) and txt.count("calcul terminé") >= len(names):
                    break
                time.sleep(1)
            seen = [n for n in names if n in txt]
            say(f"  journal d'Atlas-Fab : {len(seen)}/{len(names)} imports lancés, "
                f"{txt.count('calcul terminé')} calcul(s) terminé(s)")
            for line in txt.splitlines():
                if "Import de" in line or "calcul terminé" in line or "ERROR" in line:
                    say("    |", line.split("] ", 1)[-1])
            ok = ok and len(seen) == len(names)
            time.sleep(4)
            w2 = next((x for x in windows() if x[1] == w[1] and " — Atlas-Fab " in x[2]), w)
            say(f"  titre : « {w2[2]} »")
            say("  capture :", capture(w2[0], shots / "retour_atlas.png"))
            kill(w[1])
    finally:
        for pid in started:
            kill(pid)
        time.sleep(1)
        settings_restore(st_before)
        if recovery.exists():
            for f in set(recovery.glob("*")) - rec_before:
                f.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)
        for f in L.temp_dir().glob("essai_aller_retour*.stl"):
            f.unlink(missing_ok=True)
        same = settings_snapshot() == st_before
        say("nettoyage : réglages d'Atlas-Fab identiques :", same, "| fichiers de récupération restants :",
            len(set(recovery.glob("*")) - rec_before) if recovery.exists() else 0)
    say("RÉSULTAT :", "aller-retour réussi" if ok else "ÉCHEC")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
