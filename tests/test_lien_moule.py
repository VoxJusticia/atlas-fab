"""Lien Atlas-Fab ⇄ Silicast (ex-Morpheus, ex-Moule manchon) : fonctionne où que soient installées les deux applis,
et refuse clairement quand l'une manque. Tout se passe dans des dossiers temporaires (fiches, fausses
installations) : rien n'est écrit dans le vrai dossier LiensApplis ni dans les réglages."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from atlas_fab.integrations import moule as L

def _morpheus_liens() -> list[Path]:
    """liens.py d'une copie locale de Silicast (variable SILICAST_DIR, sinon dossiers voisins) ; test sauté sinon."""
    import os
    roots = [Path(os.environ["SILICAST_DIR"])] if os.environ.get("SILICAST_DIR") else []
    for up in list(L.ATLAS_ROOT.parents)[:2]:
        roots += sorted(up.glob("*/silicast/..")) + sorted(up.glob("*/*/silicast/.."))
    return [r / "silicast" / "liens.py" for r in roots if (r / "silicast" / "liens.py").exists()][:1]


MORPHEUS_LIENS = _morpheus_liens()


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    """Pas de variable d'environnement, pas de recherche dans les dossiers voisins, fiches dans tmp."""
    for e in L.ENVS:
        monkeypatch.delenv(e, raising=False)
    monkeypatch.setattr(L, "autodetect", lambda: None)
    cards = tmp_path / "LiensApplis"
    monkeypatch.setattr(L, "cards_dir", lambda: cards)
    return cards


def fake_exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def fake_sources(root: Path, pkg="morpheus") -> Path:
    (root / pkg).mkdir(parents=True)
    (root / pkg / "app.py").write_text("", encoding="utf-8")
    sub = "Scripts/pythonw.exe" if sys.platform == "win32" else "bin/python"
    fake_exe(root / ".venv" / sub)
    return root


def write_card(cards: Path, app_id: str, cmd: list[str], **extra):
    cards.mkdir(parents=True, exist_ok=True)
    (cards / f"{app_id}.json").write_text(json.dumps(dict(id=app_id, nom=extra.pop("nom", app_id),
                                                           commande=cmd, ouvre=[".stl"], **extra)),
                                          encoding="utf-8")


def test_installed_anywhere_via_card(isolated, tmp_path):
    exe = fake_exe(tmp_path / "D" / "Logiciels" / "Morpheus" / "Morpheus.exe")
    write_card(isolated, "morpheus", [str(exe)], nom="Morpheus")
    cmd, cwd, name = L.find_moule(None)
    assert cmd == [str(exe)] and Path(cwd) == exe.parent and name == "Morpheus"


def test_old_name_card_still_found(isolated, tmp_path):
    exe = fake_exe(tmp_path / "ailleurs" / "Moule de manchon.exe")
    write_card(isolated, "moule-de-manchon", [str(exe)], nom="Moule de manchon")
    assert L.find_moule(None)[0] == [str(exe)]


def test_stale_card_ignored_then_not_found(isolated, tmp_path):
    write_card(isolated, "morpheus", [str(tmp_path / "desinstalle" / "Morpheus.exe")])
    assert L.find_moule(None) is None


def test_sources_anywhere_via_env(isolated, tmp_path, monkeypatch):
    root = fake_sources(tmp_path / "un" / "autre" / "disque" / "morph")
    monkeypatch.setenv("MORPHEUS_DIR", str(root))
    cmd, cwd, _ = L.find_moule(None)
    assert cmd[1:] == ["-m", "morpheus"] and Path(cwd) == root


def test_old_package_sources(isolated, tmp_path, monkeypatch):
    root = fake_sources(tmp_path / "vieux", pkg="moule_manchon")
    monkeypatch.setenv("MOULE_MANCHON_DIR", str(root))
    assert L.find_moule(None)[0][1:] == ["-m", "moule_manchon.app"]


def test_setting_wins_over_card(isolated, tmp_path):
    root = fake_sources(tmp_path / "choisi")
    write_card(isolated, "morpheus", [str(fake_exe(tmp_path / "x" / "M.exe"))])

    class S:
        def value(self, key, default=None):
            return str(root) if key == L.SETTING else default
    assert Path(L.find_moule(S())[1]) == root


def test_sources_without_venv_rejected(isolated, tmp_path, monkeypatch):
    root = tmp_path / "sans_venv"
    (root / "morpheus").mkdir(parents=True)
    (root / "morpheus" / "app.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("MORPHEUS_DIR", str(root))
    assert L.find_moule(None) is None


def test_send_when_missing_shows_message_and_launches_nothing(isolated, monkeypatch):
    shown, launched = [], []
    monkeypatch.setattr(L, "_not_found", lambda win: shown.append(win) or None)
    monkeypatch.setattr(L, "launch", lambda *a: launched.append(a))

    class Win:
        settings = None
        doc = type("D", (), {"active": object()})()
    L.send_active(Win())
    assert shown and not launched


def test_atlas_card_absolute_and_readable(tmp_path):
    card_path = L.register_atlas(tmp_path)
    card = json.loads(card_path.read_text(encoding="utf-8"))
    assert card["id"] == "atlas-fab" and card["nom"] == "Atlas-Fab" and Path(card["commande"][0]).is_absolute()
    assert Path(card["commande"][0]).exists() and card["commande"][1:] == ["-m", "atlas_fab"]
    assert Path(card["dossier"]) == L.ATLAS_ROOT and ".stl" in card["ouvre"] and ".step" in card["ouvre"]
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.skipif(not MORPHEUS_LIENS, reason="sources de Silicast absentes")
def test_morpheus_code_finds_atlas_card(tmp_path, monkeypatch):
    """Le code de Silicast lui-même (silicast/liens.py) lit la fiche d'Atlas-Fab, et ignore une fiche périmée."""
    spec = importlib.util.spec_from_file_location("morpheus_liens_test", MORPHEUS_LIENS[0])
    liens = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(liens)
    monkeypatch.setattr(liens, "dossier", lambda: tmp_path)
    (tmp_path / "atlas.json").write_text("{}", encoding="utf-8")                   # ancienne fiche « Atlas »
    L.register_atlas(tmp_path)
    found = [a for a in liens.autres(".stl") if a["id"].startswith("atlas")]
    assert len(found) == 1 and found[0]["id"] == "atlas-fab" and found[0]["nom"] == "Atlas-Fab"
    assert found[0]["commande"][1:] == ["-m", "atlas_fab"] and not (tmp_path / "atlas.json").exists()
    card = json.loads((tmp_path / "atlas-fab.json").read_text(encoding="utf-8"))
    card["commande"][0] = str(tmp_path / "Atlas-Fab deplace" / "python.exe")      # Atlas-Fab déplacé / désinstallé
    (tmp_path / "atlas-fab.json").write_text(json.dumps(card), encoding="utf-8")
    assert not [a for a in liens.autres(".stl") if a["id"].startswith("atlas")]


def test_export_temp_writes_closed_stl(box):
    p = L.export_temp("pièce / essai:1", box)
    try:
        assert p.exists() and p.suffix == ".stl" and "/" not in p.name and ":" not in p.name
        import trimesh
        assert trimesh.load(p).is_watertight
    finally:
        p.unlink(missing_ok=True)


def test_silicast_card_preferred_over_old_names(isolated, tmp_path):
    old = fake_exe(tmp_path / "vieux" / "Morpheus.exe")
    new = fake_exe(tmp_path / "neuf" / "Silicast.exe")
    write_card(isolated, "morpheus", [str(old)], nom="Morpheus")
    write_card(isolated, "silicast", [str(new)], nom="Silicast")
    cmd, _cwd, name = L.find_moule(None)
    assert cmd == [str(new)] and name == "Silicast"


def test_silicast_sources_via_env(isolated, tmp_path, monkeypatch):
    root = fake_sources(tmp_path / "sources" / "silicast_repo", pkg="silicast")
    monkeypatch.setenv("SILICAST_DIR", str(root))
    cmd, cwd, name = L.find_moule(None)
    assert cmd[1:] == ["-m", "silicast"] and Path(cwd) == root and name == "Silicast"
