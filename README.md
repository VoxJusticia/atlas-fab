# Atlas-Fab : modeleur STL / STEP pour scans, pièces et impression 3D

*English summary: [see below](#english).*

**Version 1.0** · Windows · Python + C++ · logiciel libre (GPL v3)

Atlas-Fab ouvre un scan ou une pièce (STL, STEP, OBJ, PLY, 3MF), la répare, la modifie, la contrôle et la
prépare pour l'impression 3D. Il réunit dans une seule application ce qu'on fait d'habitude avec trois ou
quatre logiciels :

- **réparer et nettoyer un scan** : trous, défauts, lissage, remaillage, simplification ;
- **modifier un maillage** : épaissir, décaler, couper, percer, booléens, sculpture, édition directe des
  sommets, arêtes et faces, courbes tracées sur la surface ;
- **concevoir en CAO paramétrique** : esquisses contraintes, extrusions, perçages, congés, variables,
  plans de construction, export STEP exact, mise en plan PDF, assemblage simple ;
- **contrôler** : comparaison à une référence avec rapport PDF, épaisseur de paroi, interférences, sections ;
- **imprimer** : orientation, surplombs, évidement, envoi au trancheur ;
- **orthoprothèse** : assistant pas à pas, rectification par zones, bibliothèque de formes, envoi vers
  [Silicast](https://github.com/VoxJusticia/silicast) (moule de manchon).

**Documentation complète :** [site d'Atlas-Fab](https://voxjusticia.github.io/atlas-fab/) (démonstrations et FAQ) ·
[toutes les fonctions](https://github.com/VoxJusticia/atlas-fab/blob/main/docs/FONCTIONS.md) · [questions fréquentes](https://github.com/VoxJusticia/atlas-fab/blob/main/docs/FAQ.md).

![Atlas-Fab](https://raw.githubusercontent.com/VoxJusticia/atlas-fab/main/docs/img/atlas_accueil.png)

C'est un outil que j'ai construit pour mon propre travail. Je le partage tel quel, au cas où il serait utile
à quelqu'un.

> **100 % vibecoding.** Tout le code de ce dépôt a été écrit par une IA (Claude Code, d'Anthropic), à
> partir de mes consignes, de mes essais et de mes retours. Je n'en ai écrit aucune ligne à la main.

## Avertissement

- **Ce n'est pas un dispositif médical.** Atlas-Fab n'est ni certifié ni validé pour un usage clinique. Toute
  pièce destinée à un patient doit être contrôlée par une personne qualifiée avant usage.
- Le logiciel est fourni **sans aucune garantie** (voir [LICENSE](https://github.com/VoxJusticia/atlas-fab/blob/main/LICENSE)). Vous l'utilisez à vos risques.
- Aucun scan ni aucune donnée de patient ne sont fournis dans ce dépôt.
- Projet personnel : je ne m'engage pas à assurer de support. Vous pouvez ouvrir une issue, mais la
  réponse peut prendre longtemps, voire ne jamais venir.

## Installation (Windows)

Python **3.12** (64 bits).

**Le plus simple** (depuis PyPI, avec [pipx](https://pipx.pypa.io)) :

```powershell
py -V:3.12 -m pip install --user pipx
py -V:3.12 -m pipx install atlas-fab
atlas-fab
```

Mise à jour : `pipx upgrade atlas-fab`. Carte NVIDIA (facultatif) : `pipx inject atlas-fab "cupy-cuda12x[ctk]"`.

**Depuis les sources** :

```powershell
py -V:3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\run.ps1
```

- **Carte graphique NVIDIA (facultatif)** : les calculs de distance (épaissir, décaler, congés) passent sur
  la carte si `cupy-cuda12x` est installé (il est dans `requirements.txt` ; retirez la ligne sans carte
  NVIDIA). Sans elle, le même calcul se fait sur le processeur.
- **Accélération C++ (facultatif)** : `.\build_native.ps1` compile les algorithmes natifs (Visual Studio
  Build Tools requis). Sans eux, Atlas-Fab utilise un repli en Python, plus lent mais identique.
- Linux et macOS : non testés. Le code est en Python et Qt, il devrait fonctionner, sans garantie.

## Prise en main en 2 minutes

1. **Accueil › Importer** (Ctrl+I) : ouvrez un STL ou un STEP. Plusieurs fichiers à la fois sont acceptés.
2. **Souris** : clic droit pour déplacer la vue, molette + clic droit pour tourner, molette pour zoomer.
   Le cube en haut à droite oriente la vue d'un clic.
3. **Le ruban** range les commandes par métier : Sélection, Modifier, Courbes, Maillage, CAO, Impression,
   Orthoprothèse, Analyse. Le bouton **☰ Menu** donne la liste complète avec les raccourcis.
4. **Choisir une zone** : pinceau (B), zone lisse (R) ou courbe (C). La plupart des opérations agissent
   sur la sélection, ou sur toute la pièce sans sélection.
5. **Tout s'annule** (Ctrl+Z), et l'onglet **Historique** permet de rejouer une étape avec d'autres réglages.
6. **F1** ouvre l'aide intégrée ; **Aide › Visite guidée** montre les 5 endroits à connaître.

## Fonctions principales

| Domaine | Ce qu'on peut faire |
|---|---|
| Fichiers | STL, STEP (lecture et écriture exacte), OBJ, PLY, 3MF ; projet `.atlas` ; conversion d'unités ; sauvegarde automatique |
| Sélection | Pinceau, zone lisse, courbe 3D, sélection entre deux courbes, édition sommets / arêtes / faces |
| Modifier | Épaissir, épaisseur variable avec raccord, décaler / coque, percer, congés, couper par un plan, symétrie, échelle par paliers, marquage image ou texte, aligner deux pièces |
| Courbes | Découper, tube, anneau / bande, extruder la zone, sélectionner la zone |
| Maillage | Réparer, remplir les trous, enlever les plis, lisser, uniformiser, raffiner, simplifier, quadrangles + SubD, booléens exacts |
| CAO | Esquisses contraintes (12 contraintes, 10 types de cotes), extrusion, poche, révolution, perçages M2–M20, congé et chanfrein 3D, coque, répétitions, variables, plans, DXF, masse, mise en plan, assemblage |
| Analyse | Comparaison avec rapport PDF, épaisseur de paroi, interférences, carte des distances, sections, diagnostic, reconnaissance des formes, cotes |
| Impression | Orientation automatique, surplombs, plateau, évidement avec trous de vidange, ouverture dans PrusaSlicer |
| Orthoprothèse | Assistant en 6 étapes, rectification par zones (% ou mm), bibliothèque de formes, lien avec Silicast |

Le détail de chaque commande, avec ses raccourcis, est dans **[docs/FONCTIONS.md](https://github.com/VoxJusticia/atlas-fab/blob/main/docs/FONCTIONS.md)**.

## Tests

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
```

103 tests (environ 80 s), sur des pièces générées par le code. Les notes de développement (architecture,
historique des lots, performances) sont dans [docs/DEVELOPPEMENT.md](https://github.com/VoxJusticia/atlas-fab/blob/main/docs/DEVELOPPEMENT.md).

## Dépendances

Qt (PySide6), VTK, PyVista, NumPy, SciPy, Manifold, trimesh, PyMeshLab, OpenCASCADE (cadquery-ocp),
QtAwesome, ContourPy, et CuPy en option. Licences et rôles : [THIRD_PARTY.md](https://github.com/VoxJusticia/atlas-fab/blob/main/THIRD_PARTY.md), et
**Aide › À propos** dans l'application.

## Licence

© 2026 VoxJusticia. Atlas-Fab est un logiciel libre, distribué sous **GNU General Public License v3**
([LICENSE](https://github.com/VoxJusticia/atlas-fab/blob/main/LICENSE)). Vous pouvez l'utiliser, l'étudier, le modifier et le redistribuer, à condition de
garder cette licence et la mention d'auteur. Atlas-Fab s'appuie sur PyMeshLab, lui-même sous GPL v3.

---

## English

**Atlas-Fab** is a free STL / STEP modeller for Windows (Python + C++, Qt, VTK, OpenCASCADE). It opens a 3D
scan or a part, repairs it, edits it, checks it and prepares it for 3D printing:

- **scan repair**: holes, defects, smoothing, remeshing, decimation;
- **mesh editing**: thicken, offset, cut, drill, exact booleans, sculpting, direct vertex / edge / face
  editing, curves drawn on the surface;
- **parametric CAD**: constrained sketches, extrude, holes, fillets, variables, construction planes, exact
  STEP export, PDF drawings, simple assemblies;
- **inspection**: deviation report against a reference (PDF), wall thickness, interference, sections;
- **printing**: orientation, overhangs, hollowing with drain holes, hand-off to the slicer;
- **orthotics & prosthetics**: step-by-step wizard, zone rectification, shape library, link with
  [Silicast](https://github.com/VoxJusticia/silicast).

I built it for my own work and share it as is, in case it helps someone.
The user interface is in French. Documentation: [website](https://voxjusticia.github.io/atlas-fab/) (demos,
FAQ) and [docs/FONCTIONS.md](https://github.com/VoxJusticia/atlas-fab/blob/main/docs/FONCTIONS.md).

> **100 % vibe-coded.** All the code in this repository was written by an AI (Claude Code, by Anthropic),
> from my instructions, tests and feedback. I did not write a single line of it by hand.

### Disclaimer

- **This is not a medical device.** It is neither certified nor validated for clinical use. Any part
  intended for a patient must be checked by a qualified person.
- Provided **without any warranty** (see [LICENSE](https://github.com/VoxJusticia/atlas-fab/blob/main/LICENSE)). No scan or patient data is included.
- Personal project: no support commitment. You can open an issue, but an answer may take a long time, or
  never come.

### Installation (Windows)

Python 3.12 (64-bit). Easiest, from PyPI with [pipx](https://pipx.pypa.io):

```powershell
py -V:3.12 -m pip install --user pipx
py -V:3.12 -m pipx install atlas-fab
atlas-fab
```

From source:

```powershell
py -V:3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\run.ps1
```

`cupy-cuda12x` (NVIDIA GPU) is optional: remove it from `requirements.txt` if you have no NVIDIA card.
`build_native.ps1` optionally compiles the C++ speed-ups (Visual Studio Build Tools needed).

### License

© 2026 VoxJusticia. Free software under the **GNU GPL v3** ([LICENSE](https://github.com/VoxJusticia/atlas-fab/blob/main/LICENSE)).
Third-party libraries keep their own licenses ([THIRD_PARTY.md](https://github.com/VoxJusticia/atlas-fab/blob/main/THIRD_PARTY.md)).
