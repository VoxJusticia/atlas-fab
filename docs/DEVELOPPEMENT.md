# Atlas-Fab — notes de développement

**Version 1.0**

Modeleur STL / STEP orienté réparation, édition de maillage et préparation de pièces.

## Lancer

```powershell
.\run.ps1
```

(premier lancement : `py -V:3.12 -m venv .venv` puis `.\.venv\Scripts\python -m pip install -r requirements.txt`)

Ou le raccourci du Bureau, qui lance `.venv\Scripts\Atlas.exe` : petit lanceur natif (C, `tools/launcher/`)
qui démarre Python dans le processus « Atlas-Fab » — le gestionnaire des tâches et la barre des tâches
affichent Atlas-Fab et son icône. Recompiler : `tools\build_launcher.ps1` (MSYS2 ucrt64 gcc + windres),
puis `tools\set_shortcut.ps1`.

## Tests

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
```

94 tests (≈ 70 s), pièces de référence générées par le code : annuler / rétablir, historique rejouable,
cotes, gros maillages, trancheur (3MF), rectification par zones, bibliothèque, quads SubD, masque / symétrie de
sculpture, cube de vue, booléens (volumes exacts,
solide valide), reconnaissance des formes (pièce CAO à congés propre et bruitée), export STEP exact (aussi sur bruit de scan) et garde-fou, comparaison à une référence + rapport PDF,
préparation à l'impression (surplombs, orientation, creusage),
conversion isolée et son arrêt, fichiers STL / STEP / OBJ / PLY / 3MF / projet, unités, diagnostic + réparation, journal.

Journal : `%LOCALAPPDATA%\Atlas\logs\atlas.log` (un fichier par jour, 10 jours) — menu Aide › Ouvrir le dossier
des journaux.

## Architecture (hybride Python + C++)

Python sert de « colle » et d'interface ; **tout le calcul lourd tourne en C/C++ natif** :

| Rôle | Bibliothèque | Natif |
|---|---|---|
| Interface | Qt 6 (PySide6) | C++ |
| Rendu 3D, transparence, coupe, sélection | VTK 9 (pyvista / pyvistaqt), OpenGL GPU | C++ |
| STEP (import, export, B-rep) | OpenCASCADE 8 (`cadquery-ocp`) | C++ |
| Booléens, offset, level-set | Manifold 3 (`manifold3d`) | C++ |
| Remaillage, lissage, trous, décimation, réparation | MeshLab / VCG (`pymeshlab`) | C++ |
| Calcul vectoriel | numpy / scipy | C |
| Algorithmes maison critiques | `native/` (C++ + nanobind) | C++ |
| Voxel, champs de distance, lissage 3D | CuPy (CUDA, RTX) avec repli CPU (`atlas_fab/gpu.py`) | GPU |

Les algorithmes propres à Atlas-Fab (sélection par élément, courbes sur surface, marquage,
paliers d'échelle…) sont d'abord écrits en numpy dans `atlas_fab/native.py`, puis portés en C++
dans `native/` quand ils deviennent un goulot. `atlas_fab/native.py` charge automatiquement la
version C++ si elle est compilée, sinon le repli numpy : l'appli marche toujours.

### Arborescence

```
atlas_fab/
  core/mesh.py       Mesh = (vertices Nx3 float64, faces Mx3 int64) + conversions
  core/document.py   Objets de la scène, objet actif, annulation, règle « nouvel objet »
  core/io.py         Import / export STL et STEP
  core/project.py    Fichier projet .atlas (ZIP : project.json + meshes/*.npz + breps/*.brep)
  core/selection.py  Sélection de faces (pinceau, zone lisse, agrandir/réduire)
  core/curves.py     Courbes sur surface : spline Catmull-Rom centripète + projection exacte
  core/sketch.py     Esquisses 2D (plan + formes) -> extrusion / révolution (Manifold)
  core/editmesh.py   Édition directe sommets / arêtes / faces (fonctions pures)
  core/cad.py        Atelier CAO : esquisse paramétrique (points, lignes, cercles, arcs, contraintes),
                     solveur (moindres carrés scipy, degrés de liberté), fonctions extrusion / poche /
                     révolution / rainure
  core/sculpt.py     Pinceaux de sculpture (lisser, gonfler, tirer, creuser, aplatir, pincer)
  core/step_export.py Maillage -> STEP : facettes, faces planes fusionnées, surfaces B-spline par zones ou
                     formes exactes (plans, cylindres, cônes, sphères, tores) + B-spline pour le reste
  core/cancel.py     Arrêt des calculs (bouton « Arrêter ») : points de contrôle dans les longues boucles
  ui/ribbon.py       Ruban à onglets (Accueil, Sélection, Modifier, Courbes, Maillage, CAO, Impression,
                     Orthoprothèse, Analyse)
  viewer/viewcube.py Cube de vue (faces / arêtes / coins cliquables, animation, maison, tout voir, rotations)
  ui/theme.py        Thèmes sombre / clair (violet conservé)
  ui/about_dialog.py À propos : version, bibliothèques et licences, dossier des journaux
  ui/tour.py         Visite guidée (5 bulles) au premier lancement, relançable depuis Aide
  core/bigmesh.py    Gros maillages : simplification à écart maximal garanti (mesuré)
  core/dims.py       Cotes persistantes (repère local de l'objet), tableau, CSV
  ui/dims_panel.py   Panneau Cotes (liste, renommer, masquer, copier, CSV)
  core/slicer.py     Trancheurs installés (PrusaSlicer, OrcaSlicer, Bambu Studio, SuperSlicer, Cura), envoi 3MF
  core/rectify.py    Rectification par zones (% radial autour de l'axe, mm selon la normale, transition douce)
  ui/rectify_dialog.py Dialogue de rectification (zones depuis la sélection ou une courbe fermée, aperçu)
  core/library.py    Bibliothèque : formes paramétriques (base, pièces pratiques, orthoprothèse) + Mes modèles
  ui/library_dialog.py Dialogue Bibliothèque (réglages, dimensions, insertion)
  ui/ortho_wizard.py Assistant d’orthoprothèse (import → nettoyage → alignement → rectification → épaisseur → export)
  ui/settings_dialog.py Paramètres (Ctrl+,) : souris, affichage et panneaux, aperçu, sauvegarde, annulation
  ui/history_panel.py Onglet Historique : étapes nommées, clic = revenir à cet état
  ui/help_dialog.py  Aide (F1) : prise en main + commandes et raccourcis (cherchables)
  core/formats.py    OBJ / PLY / 3MF (lecture et écriture, plusieurs objets, couleurs, unités ; 3MF de trancheur)
  core/compare.py    Comparaison à une référence (écarts signés, statistiques, histogramme, conformité)
  ui/compare_dialog.py Contrôle qualité : carte des écarts, verdict, rapport PDF (vues, légende, tableau)
  core/printprep.py  Impression : surplombs, meilleures orientations, creusage avec trous de vidange
  ops/print_ops.py   Opération « Creuser avec trous de vidange »
  ui/print_panel.py  Préparer l'impression (Ctrl+P) : plateau, matière, surplombs, orientations
  fmt.py             Nombres au format français (4 402 triangles)
  log.py             Journal (fichier par jour) + erreurs non gérées
  core/step_worker.py Conversion STEP dans un processus séparé (un plantage d'OpenCASCADE n'arrête pas Atlas-Fab)
  core/dxf.py        Lecture / écriture DXF (sans dépendance), esquisse <-> DXF
  core/massprops.py  Matières, masse, centre de gravité, inertie (solide exact ou maillage fermé)
  core/drawing.py    Mise en plan : vues HLR, cotes, cartouche, rendu PDF (QPainter) et DXF
  core/assembly.py   Contraintes d'assemblage, résolution, nomenclature, export STEP de l'ensemble
  ui/cad_tools.py    Fenêtres Masse, Mise en plan, Assemblage, Nomenclature
  core/primitives.py Reconnaissance des formes : découpe en zones, ajustement plan / cylindre / cône / sphère / tore,
                     axes et diamètres arrondis (intention de conception), fusion des zones de même forme
  core/diagnostics.py Diagnostic du maillage (coques, trous, non-manifold, orientation, doublons,
                     auto-intersections, parois fines), « Tout réparer », épaisseur de paroi (rayon / sphère)
  ui/diagnostic_dialog.py Fenêtre « Diagnostic du maillage »
  ui/recovery.py     Sauvegarde automatique (3 min) et récupération après plantage
  splash.py          Page de démarrage (logo + barre de chargement pendant l'import des bibliothèques)
  resources/         atlas.png / atlas.ico (icône globe), splash.png (illustration de la page de démarrage)
  ops/precise_ops.py Couper par un plan, transformer précisément, prolonger jusqu'à un plan (valeurs tapées)
  viewer/mouse_map.py Correspondance souris -> caméra (préréglages, gestes par action, molette)
  ui/mouse_dialog.py  Dialogue « Contrôles de la souris »
  ui/sketch_ref.py   Esquisse : contour d'un objet, décalage, repère / rectangle sur contour, répartition
  gpu.py             Calcul CUDA (voxel, distances) avec repli CPU
  ops/               Opérations (fonctions pures Mesh -> Mesh) + registre de paramètres
  viewer/viewport.py Vue 3D, coupe, sélection par clic
  viewer/edit_tool.py Outil Édition : sélection d'éléments, rectangle, déplacement interactif (G / E)
  viewer/transform_tool.py Outils Déplacer (T) / Tourner (O) à la souris, modes d'affichage
  ui/tool_panel.py   Panneau « Options » de l'outil actif (pinceau, angle, mesure, courbe, alignement…)
  ui/align_panel.py  Alignement interactif (clics sur trous / points dans la vue)
  ui/sketcher.py     Éditeur d'esquisse plein écran (outils de tracé, contraintes, cotes)
  ui/cad_panel.py    Panneau « Atelier CAO » : esquisses, fonctions, historique, aperçu 3D
  ui/                Fenêtre, panneau des objets, dialogue générique d'opération
tools/launcher/      Lanceur natif Atlas.exe (nom de processus et icône)
native/              Module C++ (nanobind) : atlas_native
```

### Règles de conception

1. **Une opération = une fonction pure** `f(mesh_monde, params) -> mesh`. Pas d'état caché,
   donc les opérations se composent dans n'importe quel ordre.
2. **Ordre indifférent (déplacer puis épaissir ≡ épaissir puis déplacer)** : chaque objet garde
   son maillage + une transformation (position, rotation, échelle). Avant une opération géométrique,
   la transformation est « cuite » dans le maillage (coordonnées monde, en mm). Ainsi une épaisseur
   de 2 mm vaut 2 mm partout, quel que soit le déplacement fait avant ou après.
3. **Nouvel objet ou modification** : chaque dialogue d'opération a la case
   « Créer un nouvel objet (garder l'original) ». Le résultat devient l'objet actif,
   l'original reste intact dans la liste (masqué pour ne pas se superposer).
4. **Sélection = indices de faces** : elle survit aux déplacements / changements d'échelle ;
   elle est effacée quand la géométrie de l'objet change.
5. Les opérations tournent dans un thread : l'interface ne gèle jamais.

## État

- [x] Import STL / STEP, export STL / STEP (B-rep d'origine conservée si non modifiée)
- [x] Liste d'objets : couleur (#7768D0), opacité, visibilité, échelle isotrope ou non, position
- [x] Fond #4B4B4B modifiable, vue en coupe X/Y/Z, sélection par clic, poser sur Z = 0
- [x] Réparer, remplir les trous, lissage (Taubin / Laplacien / HC)
- [x] Remaillage : uniformiser (l), raffiner (l_max), simplifier (taille max en Mo)
- [x] Union / différence / intersection (Manifold) + remaillage automatique de la seule zone de coupe
- [x] Annuler (Ctrl+Z), icônes (Material Design via qtawesome)
- [x] Projet `.atlas` : tous les objets, propriétés, sélections, B-rep STEP exacte, fond, caméra
- [x] Sélection de faces : pinceau (B), zone lisse par angle (R), tout / rien / inverser / agrandir / réduire
- [x] Épaissir la sélection ou tout l'objet (extérieur / intérieur / centré, épaisseur conservée aux coins vifs)
- [x] Supprimer / extraire la sélection
- [x] Édition sommets / arêtes / faces type Blender (Tab) : clic, Maj / Ctrl, rectangle (éléments visibles),
      tout / inverser / agrandir / pièce liée ; G déplacer à la souris (X / Y / Z / N = axe, valeur tapée),
      E extruder les faces (pièce toujours fermée), déplacer de / normale / échelle / rotation, subdiviser,
      fusionner, supprimer ; influence douce (rayon) pour déformer en douceur
- [x] Décaler tout l'objet / évider / coque extérieure : champ de distance (GPU) + distance exacte en bande
      (multi-cœur), précision bien inférieure au voxel, résultat toujours fermé, simplifié sous tolérance
- [x] Percer au point visé (centre de la vue ou de la sélection), axe vue ou normale, jeu automatique
- [x] Différence avec marge (jeu) : l'objet retiré est d'abord décalé de la marge
- [x] Courbes sur surface : spline lisse par points éditables (ajout, déplacement, insertion, suppression), ouvertes ou fermées, sauvegardées dans le projet, liées à l'objet
- [x] Découpe exacte selon une courbe fermée : sélectionner la zone / séparer en 2 / garder un côté
- [x] Tube autour d'une courbe (rayon, décalage depuis la surface)
- [x] Module GPU (champ de distance 600× plus rapide que le CPU) prêt pour les outils voxel
- [x] Esquisses (Ctrl+K) sur XY / XZ / YZ ou sur la sélection : rectangle (coins arrondis), cercle, oblong,
      polygone régulier, contour libre ; formes ajoutées ou retirées (trous), cotes éditables, grille et
      aimantation, coupe / silhouette de la pièce en référence, aperçu 3D en direct
- [x] Extrusion (sens, symétrique, départ décalé, dépouille) et révolution (axe, angle) : nouvel objet,
      union, poche / perçage ou intersection avec l'objet actif (booléens exacts)
- [x] Congés : par arête, exact type CAO (arêtes vives sélectionnées ou toutes, convexes et/ou rentrantes),
      ou boule roulante (coins sphériques ; Minkowski exact ou champ de distance pour les grosses pièces) ;
      résultat simplifié automatiquement (écart max réglable, 0,01 mm par défaut, voxel / 20 au moins en champ de
      distance, pièce toujours fermée) : demi-moule de l'exemple 835 000 → 166 000 triangles
- [x] Symétrie X / Y / Z (centre, origine ou valeur) : miroir, symétriser (une moitié + reflet soudés), miroir + original
- [x] Aligner un objet sur un autre : axes de trous / pions (sélections, appariement auto), points caractéristiques
      (points de courbe dans l'ordre), recalage fin des surfaces (ICP point-plan, pré-alignement global)
- [x] Outil Mesurer (M) : distance + ΔX/ΔY/ΔZ, diamètre par 3 points, angle, trou / cylindre en 1 clic
- [x] Marquage PNG / texte (niveaux de gris → profondeur, transparent = intact), graver / embosser,
      rotation, décalage, répétition avec espacement ; placé au point cliqué (« Choisir le point sur la pièce »,
      perpendiculaire à la surface), au centre de la sélection ou au centre de la vue — la sélection place le marquage,
      elle ne le limite que si « Seulement sur les faces sélectionnées » est coché ; pièce toujours fermée,
      simplifiée automatiquement (zones planes allégées)
- [x] Marquage : zone au choix dans la fenêtre (autour du point visé ou cliqué, faces sélectionnées, intérieur
      d'une courbe 3D — fermée automatiquement si besoin, courbes de tous les objets posées sur la pièce —, ou
      **régions entre les courbes** : toutes les courbes 3D découpent la pièce d'un coup — ouvertes ou fermées,
      croisements compris —, on clique la région voulue, Ctrl/Maj+clic pour en ajouter / retirer, Alt+clic retire,
      Entrée valide, Échap revient ; `cut_with_curves` dans `ops/curve_ops.py`) et disposition (une fois au centre, ou répétée pour remplir la zone) ; aperçu en
      direct sur la pièce (contours en bleu) ; « Choisir le point… » : clic sur la pièce, perpendiculaire à la surface
- [x] Motifs prêts (`atlas_fab/ops/patterns.py`) : trous ronds en grille ou en quinconce, nid d'abeille, trous carrés,
      losanges, fentes, rainures ; taille et espacement (mur) réglables, période exacte répétée sans couture,
      gravés, embossés ou percés
- [x] Face cliquée (Navigation) mise en évidence : toute la face jusqu'aux arêtes vives, en clair + contour blanc
- [x] Atelier maillage : Ctrl ou Maj + clic ajoute à la sélection (re-clic retire), Alt retire
- [x] Panneaux latéraux compressibles : libellé court puis icône seule quand la place manque (texte en infobulle),
      titres abrégés, champs rétrécissables ; jamais de contenu coupé (barre de défilement en dernier recours)
- [x] Traitement de l'image de marquage : niveaux de gris à contraste automatique (une image couleur terne
      utilise toute la profondeur), ou bords détectés → noir et blanc pur (Canny calculé sur les couleurs :
      rouge et bleu de même luminosité restent séparés ; épaisseur des traits en mm, sensibilité réglable)
- [x] Marquage traversant : les zones plus sombres que le seuil percent la pièce (contours lissés, trous des
      lettres conservés, profondeur de perçage ou toute la pièce, répétition sur la sélection)
- [x] Analyse par sections (aire, périmètre, étendue, aire commune entre 2 objets ; tableau copiable / CSV)
- [x] Vue en coupe : contours de coupe et aires en direct
- [x] Interférences : volume commun (objet rouge) ou jeu minimal tracé ; carte des distances en couleurs
- [x] Échelle par paliers le long d'un axe (ex. −3 % tous les 40 mm), transitions douces ou progressif

### Interface et souris

- Clic gauche = **sélection uniquement** (objet, face, point de courbe avec l'outil Courbe C).
  Navigation type CATIA / FreeCAD par défaut : clic droit glissé = déplacer, molette (clic) + clic droit maintenus =
  tourner, molette = zoom, Ctrl + clic droit = zoom. Affichage › Contrôles de la souris… : préréglages (CATIA /
  FreeCAD, Atlas classique, Blender, SolidWorks, Fusion 360) ou chaque action (tourner, déplacer, zoomer) réglée sur
  deux gestes au choix ; molette : vitesse, sens, zoom vers le curseur.
- Fenêtre maximisée ; panneaux défilants ; chaque outil ouvre son panneau d'options.
- Barre « Vue 3D » au-dessus de la vue : navigation, déplacer, tourner, mesurer, affichage
  (plein / arêtes / fil de fer / rayons X), perspective / orthographique, cadrer, vues standard.
- Courbes : seules celles de l'objet actif sont affichées ; une opération qui crée un nouvel objet ne les
  copie que si on le demande. Points de courbe éditables au clavier (tableau X / Y / Z).

### Ajouts récents

- [x] Épaissir : épaisseur constante (vérifiée), 40× plus rapide
- [x] Pinceau de sculpture : type, rayon ([ / ]), intensité, atténuation
- [x] Courbe → anneau (profil rectangle / arrondi / chanfreiné) et extrusion de la zone fermée (bossage,
      poche, selon les normales locales ou la normale moyenne)
- [x] Marquage limité à la zone intérieure d'une courbe fermée
- [x] Alignement entièrement graphique (clic sur les trous / points de chaque objet)
- [x] Atelier CAO (menu CAO, Ctrl+K) : esquisse sur plan, plan décalé ou face cliquée (Ctrl+Maj+F) ;
      ligne en chaîne, rectangle, cercle, arc (centre / 3 points), oblong, polygone, point, congé, construction ;
      contraintes (coïncident, horizontal, vertical, parallèle, perpendiculaire, tangent, égal, fixe,
      point sur ligne, milieu, symétrique) et cotes (distance, horizontale, verticale, rayon, diamètre, angle),
      degrés de liberté affichés ; fonctions extrusion, poche, révolution, rainure (cote, symétrique, à travers
      tout, nouvel objet / ajout / retrait / intersection) avec aperçu ; esquisses ré-éditables, sauvegardées
- [x] Export STEP d'un maillage : choix facettes / faces planes fusionnées / **surfaces B-spline** (zones lisses
      séparées par les arêtes vives, plans exacts, solide fermé ; zone mal approchée laissée en facettes)
- [x] Travail chiffré, sans viser à l'écran : Modifier › Couper par un plan (position tapée, garder un côté ou
      séparer en 2), Transformer précisément (centre de section → origine, rotations au degré près, translation),
      Prolonger jusqu'à un plan (poches de démoulage) ; boîte englobante X / Y / Z dans le panneau Objet
- [x] Esquisse › Pièce de référence : contour (section ou silhouette) d'un objet comme géométrie exacte et décalable,
      repère sur le contour (angle), rectangle posé sur le contour (ergot), répartition de trous le long d'un contour
- [x] Exemple complet `exemples/moule_manchon.py` : moule de manchon recréé uniquement avec les fonctions d'Atlas-Fab
      (chaque étape = un menu / bouton, valeurs tapées) ; écart médian 0,02 mm avec le générateur d'origine
- [x] Analyse › **Diagnostic du maillage** (Ctrl+Maj+D) : coques et débris, trous, arêtes non-manifold, normales
      incohérentes ou coque retournée, triangles dégénérés, doublons, auto-intersections, parois sous l'épaisseur
      mini ; chaque problème « Montrer » sur la pièce, **Tout réparer** en un clic (annulable)
- [x] Analyse › **Épaisseur de paroi** (Ctrl+Maj+T) : carte de couleurs avec légende, rouge sous le minimum ;
      méthode rayon (paroi d'en face) ou sphère inscrite
- [x] Analyse › **Reconnaître les formes** : la pièce colorée par plan / cylindre / cône / sphère, diamètres donnés
- [x] Export STEP **Formes exactes** : plans, perçages, alésages, chanfreins coniques et calottes écrits en vraies
      surfaces (éditables dans la CAO, cercles exacts sur les bords, Ø arrondis à la cote ronde) ; le reste en
      B-spline ; une pièce organique bascule seule en B-spline. Pièce CAO maillée à congés R3 : 16 faces exactes,
      volume identique à l'original
- [x] **Tores** dans la reconnaissance de formes et l'export STEP exact : congés autour d'un trou ou d'un bossage
      écrits en vraies surfaces toriques (pièce à congés r 1,5 / r 2 : volume identique à la CAO)
- [x] Page de démarrage avec logo et barre de chargement ; icône globe (lisible en 16 px), l'illustration
      « fragments de maillage » sur la page de démarrage
- [x] Stabilité : sauvegarde automatique toutes les 3 min, récupération proposée au lancement après un plantage ;
      conversion STEP exécutée dans un processus séparé
- [x] Vitesse : ajustements avec jacobiennes analytiques, boucles vectorisées (numpy / scipy), une pièce organique
      est reconnue et basculée en B-spline dès qu'elle dépasse 1 500 zones (moule : 60 s → 15 s)
- [x] Booléens comme Blender (solveur Manifold) : seule la vraie zone de coupe (sommets d'intersection) est
      remaillée, extraite seule puis recousue exactement → perçage d'un moule de 166 000 triangles 79 s → 2,7 s,
      union moule + moignon 61 s → 0,2 s ; résultat toujours fermé et valide, sinon booléen brut rendu
- [x] Reconnaissance sur maillage bruité (scan) : fragments rattachés à la forme voisine (règle « forme la plus
      simple »), zones d'un seul tenant ; pièce à congés bruitée à 0,01 mm reconnue comme la CAO. Export exact :
      sommets posés sur les formes, cercles de raccord / tangence exacts ; un solide invalide n'est jamais écrit
      (repli automatique en B-spline)
- [x] Fiabilité : **Rétablir** (Ctrl+Y / Ctrl+Maj+Z) ; une opération = une seule étape d'annulation (même si
      elle crée plusieurs objets) ; annulations limitées à 50 et à 1,5 Go de maillages (au moins 3 gardées) ;
      bouton **Arrêter** dans la fenêtre de calcul (la conversion STEP est tuée net) ; **journal** des calculs et
      des erreurs ; suite de tests pytest. « Tout réparer » ne laisse plus de triangles plats après bouchage
- [x] Interface : **ruban à onglets** libellés (fini la barre d'icônes qui débordait, plus de doublons) ;
      navigation / affichage / coupe dans la barre de la vue 3D ; **repère de navigation cliquable** en haut
      à droite de la vue (clic sur un axe = vue alignée) ; onglets Scène / Atelier CAO en haut ; infos de
      l'objet (dimensions, volume, fermé / ouvert) juste sous la liste ; bloc Courbes affiché seulement
      quand il sert ; milliers séparés à la française ; thème violet sur tout le ruban ; plus de barre de menus :
      le même arbre complet est derrière le bouton **☰ Menu** (tous les raccourcis restent actifs) ; bloc **Vue**
      (navigation, affichage, coupe) à droite du ruban, la vue 3D garde toute la hauteur ; accès rapide
      Enregistrer / Annuler / Rétablir / Paramètres / Aide en haut à droite ; panneau d'options masqué en Navigation
- [x] Ergonomie : **aperçu en direct** dans les dialogues d'opération (résultat en violet clair, recalculé à
      chaque réglage, vue 3D manipulable pendant le réglage, erreurs affichées dans le dialogue ; « Appliquer »
      reprend l'aperçu sans recalcul) ; **Historique** cliquable ; **Paramètres** unifiés ; **Aide** F1 ;
      boutons standard en français
- [x] Formats et unités : import / export **3MF** (unité, couleurs, un objet par pièce ; lit aussi les 3MF des
      trancheurs à composants et fichiers internes), **OBJ** (+ .mtl : couleurs, un objet par « o »), **PLY** ;
      export de l'objet actif ou de tous les objets visibles ; STEP et 3MF convertis en mm d'après leur unité ;
      STL / OBJ / PLY : unité réglable (Paramètres › Import), et question si la taille est invraisemblable en mm
      (< 0,5 mm ou > 20 m) ; Édition › **Convertir les unités** pour corriger un objet déjà importé
- [x] Contrôle qualité : Analyse › **Comparer à une référence** (Ctrl+Maj+Q) : écart signé scan / CAO en couleurs
      (vert dans la tolérance, rouge en trop, bleu en manque), min / max / moyenne / écart-type / 5–95 %,
      % dans la tolérance, verdict conforme ou non ; **rapport PDF** A4 (3 vues, légende, tableau, histogramme)
- [x] Impression : onglet **Impression** › Préparer (Ctrl+P) : taille du plateau (la pièce tient-elle ?), matière
      → masse en grammes, surplombs colorés selon l'angle, **meilleures orientations proposées** (surface à
      supporter, hauteur, appui) avec aperçu et application ; **Creuser avec trous de vidange** (paroi, nombre et
      Ø des trous placés aux points bas de la cavité). Les supports eux-mêmes restent du ressort du trancheur
- [x] STEP exact sur scan : la coupe d'un anneau de congé suit la surface exacte (avant, sur un scan bruité,
      elle s'enroulait autour du tore et retournait tout un bossage → repli B-spline) ; bruit léger (≈ 0,01 mm)
      → solide exact valide ; au-delà le garde-fou repasse en B-spline, jamais de STEP faux
- [x] Lot 6 — **Vue** : **cube de vue** façon Fusion (faces, arêtes et coins cliquables, transitions animées,
      glisser pour tourner, maison = iso + tout voir, bouton « tout voir », rotations de 90°, flèches vers la face
      voisine) ; **grille** au sol en mm à pas adaptatif 1 / 10 / 100 mm (désactivée par défaut, Ctrl+Maj+G) ;
      **plateau d'impression** à la taille de l'imprimante ; affichage allégé pendant les mouvements de caméra
      au-delà de 1,5 M triangles (les calculs utilisent toujours le maillage complet)
- [x] Lot 6 — **Confort** : À propos (versions, licences, journaux) ; thème **clair** ou sombre ; **tolérances par
      défaut** (simplification, comparaison, angle de surplomb, arêtes vives, ajustement des formes) reprises
      partout ; **visite guidée** au premier lancement (Aide › Visite guidée) ; à l'import d'un fichier
      au-delà de 2 M triangles : « Simplifier à N triangles (écart max 0,02 mm) » ou « Garder tel quel »
- [x] Lot 6 — **Cotes persistantes** : Mesurer puis « Garder la cote » (Ctrl+Maj+M) ; attachées à l'objet (suivent
      ses déplacements), panneau Cotes, enregistrées dans le projet, copier / CSV, ajoutées au rapport PDF de
      comparaison ; affichage désactivé par défaut (Affichage › Afficher les cotes)
- [x] Lot 6 — **Sculpture** : symétrie X / Y / Z (centre de l'objet ou origine) ; pinceau **Masque** (zones
      protégées en gris, Ctrl = effacer), masquer la sélection, inverser, effacer ; le masque est enregistré
- [x] Lot 6 — **Historique rejouable** : double-clic sur une opération réglable (icône crayon) → son dialogue avec
      ses réglages ; les étapes suivantes sont recalculées ; arrêt avec message si une étape ne peut pas l'être
      (retouche manuelle, déplacement…), au choix garder le résultat ou tout remettre comme avant
- [x] Lot 6 — Maillage › **Quadrangles + SubD** (remaillage en quads puis Catmull-Clark) pour les formes organiques
- [x] Lot 6 — Impression › **Trancheur** (Ctrl+Maj+P) : les objets visibles partent en 3MF dans PrusaSlicer
      (ou OrcaSlicer, Bambu Studio, SuperSlicer, Cura — détectés, ou choisis dans Paramètres) pour les supports
- [x] Lot 6 — Onglet **Orthoprothèse** : **Assistant** pas à pas ; **Rectification par zones** (Ctrl+Maj+R : zones
      depuis une courbe fermée ou la sélection, +3 % radial ou −5 mm selon la normale, transition douce, aperçu) ;
      **Bibliothèque** (Ctrl+Maj+B) : 10 formes de base, 5 pièces pratiques (plaque perforée, entretoise, pion de
      centrage, logement d'écrou M3–M10, passant de sangle), 4 formes d’orthoprothèse (manchon conique, coque /
      gouttière, plaque cintrée, patin) et **Mes modèles** (objet actif enregistré, réinsérable partout)
- [x] Lot 7A — **CAO paramétrique** : solides exacts OpenCASCADE ; chaque pièce garde son **arbre de construction**
      (Atelier CAO) : modifier une fonction (double-clic), modifier son esquisse (la pièce suit), désactiver,
      renommer, réordonner, supprimer ; fonction en erreur en rouge ; STEP exporté exact ; un STEP importé devient
      une pièce CAO à sa 1re fonction ; les maillages (scans) gardent le booléen direct, non paramétrique
- [x] Lot 7A — **Esquisse** : spline (ouverte ou fermée), ellipse, texte (police, hauteur, gras, angle) ; congé et
      **chanfrein 2D**, **ajuster** (couper un morceau), **prolonger**, **décaler**, **symétrie**, **répétition**
      linéaire / grille / circulaire ; **projeter les arêtes** d'une pièce (références fixes, cotables) ; cotes
      **perpendiculaire**, **entre lignes**, **entre centres** ; double-clic sur une cote pour la modifier
- [x] Lot 7B — **Perçages** aux points d'une esquisse : simple, lamage, fraisage, taraudé ; vis M2–M20 (passage,
      lamage CHC, fraisure 90°, perçage avant taraudage) ; traversant ou borgne avec pointe de foret
- [x] Lot 7B — **Congé** et **chanfrein 3D** (arêtes cliquées dans la vue, ou toutes), **coque** (faces ouvertes
      cliquées, épaisseur dedans ou dehors), **répétition** linéaire / grille / circulaire de fonctions et
      **symétrie** ; les arêtes et faces sont retrouvées par leur signature quand la pièce change de cotes
- [x] Lot 7B — **Variables de conception** (Ctrl+Alt+V : L = 60, e = L / 20…) utilisables dans les cotes
      d'esquisse et les réglages des fonctions (champ violet = lié) ; **plans de construction** décalés, inclinés,
      par 3 points ou sur une face : les esquisses posées dessus suivent leurs modifications
- [x] Lot 7C — **DXF** : import (lignes, arcs, cercles, polylignes à arrondis, splines, ellipses, textes, blocs,
      unités) dans une esquisse contraignable, export R12 de l'esquisse ; **propriétés de masse** (matière par
      pièce, masse, centre de gravité, matrice et moments principaux d'inertie, exact sur les solides)
- [x] Lot 7C — **Mise en plan** PDF / DXF : vues de face, dessus, gauche (projection européenne) et isométrique,
      lignes cachées exactes, cotes d'encombrement, Ø / R annotés, cartouche (matière, masse, échelle, ISO 2768-m)
- [x] Lot 7C — **Assemblage simple** : contraintes Plaquer / Aligner / Axes confondus entre pièces (faces
      cliquées, recalage, annulable, enregistré dans le projet), **nomenclature** CSV, **export STEP** de l'ensemble

## Lien avec Silicast (ex-Silicast, ex-Moule manchon)

- **Atlas-Fab → Silicast** : Menu › Fichier › **Envoyer vers Silicast…** écrit l'objet actif dans un STL temporaire
  et ouvre Silicast avec ce fichier comme moignon.
- **Silicast → Atlas-Fab** : dans Silicast, après un calcul, **Envoyer les pièces vers… › Atlas-Fab** ouvre le noyau,
  les demi-moules et le liner dans Atlas-Fab (`python -m atlas_fab fichier1.stl fichier2.stl…` importe les fichiers donnés).
- **Où que soient installées les deux applis** : chacune dépose à chaque lancement une fiche dans
  `%APPDATA%\LiensApplis\` (chemin absolu de son programme, ignorée s'il n'existe plus). Il suffit donc d'avoir
  lancé l'autre appli une fois. À défaut, Atlas-Fab cherche Silicast dans le réglage `integrations/moule_manchon`, puis
  dans `MORPHEUS_DIR` / `MOULE_MANCHON_DIR`, puis dans les dossiers voisins. S'il ne le trouve pas, un message
  propose de choisir le dossier. Code : `atlas_fab/integrations/moule.py`. Tests : `tests/test_lien_moule.py`.
  Essai réel aller-retour avec captures : `.venv\Scripts\python tools\lien_moule_aller_retour.py [dossier_pièces]`.
