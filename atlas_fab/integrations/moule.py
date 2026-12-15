r"""Lien avec Silicast, ex-Morpheus, ex-« Moule manchon » (générateur de moule de manchon, application
séparée), dans les deux sens. Les trois noms sont reconnus (fiche « silicast », « morpheus » ou
« moule-de-manchon », paquet `silicast`, `morpheus` ou `moule_manchon`).

Les deux applis suivent la convention « LiensApplis » de Silicast (silicast/liens.py) : à chaque
démarrage, chaque appli dépose une petite fiche JSON dans un dossier partagé de l'utilisateur
(Windows : %APPDATA%\LiensApplis\<id>.json) qui dit comment la lancer et quels fichiers elle ouvre :

    {"id": "atlas-fab", "nom": "Atlas-Fab", "version": "…", "commande": [".../pythonw.exe", "-m", "atlas_fab"],
     "dossier": "<dossier d'Atlas-Fab>", "ouvre": [".stl", ".step", …]}

Envoyer des fichiers = lancer `commande + [fichier1, fichier2…]` ; l'appli qui reçoit les ouvre.

Atlas-Fab → Silicast : Fichier › « Envoyer vers Silicast… » écrit l'objet actif (coordonnées monde,
mm) dans un STL temporaire et lance Silicast avec ce fichier (ouvert comme moignon).
Silicast → Atlas-Fab : son bouton « Envoyer les pièces vers… › Atlas-Fab » lit la fiche d'Atlas-Fab et lance
`python -m atlas_fab pièce1.stl pièce2.stl…` (Atlas-Fab importe les fichiers passés en ligne de commande).

Où que soient installées les deux applis, aucun chemin n'est écrit en dur. Emplacement de Silicast,
dans l'ordre :
  1. réglage QSettings « integrations/moule_manchon » (dossier choisi quand rien n'est trouvé) ;
  2. variables d'environnement SILICAST_DIR, MORPHEUS_DIR ou MOULE_MANCHON_DIR (dossier des sources) ;
  3. fiche LiensApplis (déposée par Silicast à chacun de ses lancements, depuis les sources ou
     l'exécutable installé : chemin absolu, ignorée si le programme n'existe plus) ;
  4. recherche automatique : dossiers voisins d'Atlas-Fab contenant silicast/app.py (ou morpheus/, moule_manchon/)
     et un .venv.
Rien trouvé : message clair, avec choix du dossier (mémorisé).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SETTING = "integrations/moule_manchon"
ENVS = ("SILICAST_DIR", "MORPHEUS_DIR", "MOULE_MANCHON_DIR")
ATLAS_ROOT = Path(__file__).resolve().parents[2]
NAME = "Silicast"                               # nom par défaut ; sinon celui de la fiche
MOULE_IDS = ("silicast", "morpheus", "moule-de-manchon")    # nom actuel, puis anciens noms
MOULE_ID = MOULE_IDS[0]
PACKAGES = ("silicast", "morpheus", "moule_manchon")
ATLAS_ID = "atlas-fab"                         # fiche actuelle
ATLAS_OLD_IDS = ("atlas",)                     # ancienne fiche (nom « Atlas ») : retirée, sinon l'appli apparaîtrait deux fois


# ---------------------------------------------------------------------------------------------- fiches
def cards_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "LiensApplis"


def atlas_command() -> list[str]:
    exe = Path(sys.executable)
    if sys.platform == "win32" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"          # pas de fenêtre de console
    return [str(exe), "-m", "atlas_fab"]


def register_atlas(directory: Path | None = None) -> Path | None:
    """Dépose (ou met à jour) la fiche d'Atlas-Fab, pour que Silicast puisse lui envoyer ses pièces.
    Sans effet en cas d'erreur. Renvoie le chemin de la fiche."""
    from .. import __version__
    from ..core import io, project
    try:
        d = Path(directory) if directory else cards_dir()
        d.mkdir(parents=True, exist_ok=True)
        card = dict(id=ATLAS_ID, nom="Atlas-Fab", version=__version__, commande=atlas_command(),
                    dossier=str(ATLAS_ROOT), ouvre=[*io.MODEL_EXT, project.EXTENSION], maj=int(time.time()))
        tmp = d / f"{ATLAS_ID}.json.tmp"
        tmp.write_text(json.dumps(card, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d / f"{ATLAS_ID}.json")
        for old in ATLAS_OLD_IDS:
            (d / f"{old}.json").unlink(missing_ok=True)
        return d / f"{ATLAS_ID}.json"
    except OSError:
        return None


def read_card(app_id: str, directory: Path | None = None) -> dict | None:
    """Fiche d'une autre appli, si sa commande existe encore (sinon : désinstallée ou déplacée)."""
    f = (Path(directory) if directory else cards_dir()) / f"{app_id}.json"
    try:
        card = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    cmd = card.get("commande") or []
    return card if cmd and Path(cmd[0]).exists() else None


# ---------------------------------------------------------------------------------------------- recherche
def package_in(d) -> str | None:
    """Paquet Python de Silicast présent dans le dossier `d` (sources), ou None."""
    for pkg in PACKAGES:
        if d and (Path(d) / pkg / "app.py").is_file():
            return pkg
    return None


def is_moule_dir(d) -> bool:
    return package_in(d) is not None


def python_for(root) -> Path | None:
    """Python de l'environnement des sources de Silicast (pythonw : pas de console sous Windows)."""
    for rel in (".venv/Scripts/pythonw.exe", ".venv/Scripts/python.exe", ".venv/bin/python",
                "venv/Scripts/pythonw.exe", "venv/Scripts/python.exe", "venv/bin/python"):
        if (Path(root) / rel).is_file():
            return Path(root) / rel
    return None


def autodetect() -> Path | None:
    for up in list(ATLAS_ROOT.parents)[:3]:
        for pat in [f"{'*/' * n}{pkg}/app.py" for pkg in PACKAGES for n in (0, 1, 2)]:
            try:
                hits = sorted(up.glob(pat))
            except OSError:
                continue
            for h in hits:
                if python_for(h.parent.parent) is not None:
                    return h.parent.parent
    return None


def _from_dir(root) -> tuple[list[str], str, str] | None:
    py, pkg = python_for(root), package_in(root)
    if not (py and pkg):
        return None
    # Silicast (ex-Morpheus) : `python -m <paquet> fichier` (écran de chargement) ; plus ancien : moule_manchon.app
    if pkg in ("silicast", "morpheus"):
        return [str(py), "-m", pkg], str(root), NAME if pkg == "silicast" else "Morpheus"
    return [str(py), "-m", "moule_manchon.app"], str(root), "Moule manchon"


def moule_card(cards: Path | None = None) -> dict | None:
    for app_id in MOULE_IDS:
        card = read_card(app_id, cards)
        if card:
            return card
    return None


def find_moule(settings=None, cards: Path | None = None) -> tuple[list[str], str, str] | None:
    """(commande sans les fichiers, dossier de travail, nom affiché) pour lancer Silicast, ou None."""
    for c in ((settings.value(SETTING, "") or "") if settings is not None else "",
              *(os.environ.get(e, "") for e in ENVS)):
        if c and _from_dir(c):
            return _from_dir(c)
    card = moule_card(cards)
    if card:
        cwd = card.get("dossier") or str(Path(card["commande"][0]).parent)
        return list(card["commande"]), cwd, card.get("nom") or NAME
    root = autodetect()
    return _from_dir(root) if root else None


def display_name() -> str:
    card = moule_card()
    return (card.get("nom") if card else None) or NAME


def launch(cmd: list[str], cwd: str, files) -> subprocess.Popen:
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    return subprocess.Popen([*cmd, *[str(Path(f).resolve()) for f in files]],
                            cwd=cwd if cwd and Path(cwd).is_dir() else None, **kw)


# ---------------------------------------------------------------------------------------------- fichiers
def temp_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "atlas_vers_moule"
    d.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for f in d.glob("*.stl"):          # ménage : envois de plus de 2 jours
        try:
            if now - f.stat().st_mtime > 2 * 86400:
                f.unlink()
        except OSError:
            pass
    return d


def export_temp(name: str, mesh) -> Path:
    from ..core import io
    safe = re.sub(r"[^\w\-. ]+", "_", name).strip(" .") or "piece"
    path = temp_dir() / f"{safe}.stl"
    io.save_stl(path, mesh)
    return path


# ---------------------------------------------------------------------------------------------- interface
def install(win, menu):
    """Crochet appelé par MainWindow._build_menus : action du menu Fichier + fiche LiensApplis d'Atlas-Fab."""
    name = display_name()
    win.a["send_moule"] = win._act(menu, f"Envoyer vers {name}…", lambda: send_active(win),
                                   needs_obj=True, ico="export_stl",
                                   tip=f"Ouvre l'objet actif dans {name} (moule de manchon)")
    if "pytest" not in sys.modules:       # les tests ne laissent pas de fiche derrière eux
        register_atlas()


def _not_found(win) -> tuple[list[str], str, str] | None:
    """Message clair + choix manuel du dossier (mémorisé)."""
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    box = QMessageBox(QMessageBox.Information, NAME, f"{NAME} est introuvable.", parent=win)
    box.setInformativeText(f"Lancez {NAME} une fois sur cet ordinateur (il se fait alors connaître d'Atlas-Fab, "
                           "où qu'il soit installé), ou indiquez le dossier de ses sources (celui qui contient "
                           f"« silicast » et son .venv), ou définissez la variable d'environnement {ENVS[0]}.")
    b = box.addButton("Choisir le dossier…", QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Cancel)
    box.exec()
    if box.clickedButton() is not b:
        return None
    d = QFileDialog.getExistingDirectory(win, f"Dossier de {NAME}", str(ATLAS_ROOT.parent))
    if not d:
        return None
    if not is_moule_dir(d):
        QMessageBox.warning(win, NAME, f"« {d} » ne contient pas silicast/app.py (ni morpheus/, moule_manchon/).")
        return None
    if python_for(d) is None:
        QMessageBox.warning(win, NAME, f"« {d} » n'a pas d'environnement Python (.venv) : créez-le d'abord "
                            f"(voir le README de {NAME}).")
        return None
    win.settings.setValue(SETTING, d)
    return _from_dir(d)


def send_active(win):
    """Action « Envoyer vers Silicast… » de la fenêtre principale."""
    obj = win.doc.active
    if obj is None:
        return
    found = find_moule(win.settings) or _not_found(win)
    if found is None:
        return
    cmd, cwd, app = found
    mesh, name = obj.world_mesh(), obj.name

    def job():
        path = export_temp(name, mesh)
        launch(cmd, cwd, [path])
        return path

    win.tasks.run(f"Envoi vers {app}…", job,
                  lambda path, s: win.statusBar().showMessage(
                      f"« {name} » envoyé à {app} ({path.name}) : sa fenêtre s'ouvre.", 15000),
                  win._error)
