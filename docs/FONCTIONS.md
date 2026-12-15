# Atlas-Fab — toutes les fonctions

Référence de chaque commande, telle qu'elle apparaît dans le menu **☰ Menu** (le ruban reprend les mêmes
commandes, rangées par onglet). Entre crochets : le raccourci clavier. La description est celle de
l'infobulle dans l'application.

Sommaire : [Fichier](#fichier) · [Édition](#édition) · [Sélection](#sélection) · [Modifier](#modifier) ·
[Courbes](#courbes) · [Maillage](#maillage) · [Impression](#impression) · [Orthoprothèse](#orthoprothèse) ·
[CAO](#cao) · [Analyse](#analyse) · [Affichage](#affichage) · [Aide](#aide) ·
[Atelier d'esquisse](#atelier-desquisse) · [Pinceaux de sculpture](#pinceaux-de-sculpture) ·
[Souris et clavier](#souris-et-clavier) · [Panneaux](#panneaux)


## Fichier

Ouvrir, enregistrer, importer et exporter.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Nouveau projet | `Ctrl+N` | Vide la scène (propose d'enregistrer avant). |
| Ouvrir un projet… | `Ctrl+O` | Ouvre un projet `.atlas` : objets, courbes, esquisses, historique, vue. |
| Enregistrer | `Ctrl+S` | Enregistre le projet `.atlas` (un seul fichier, tout compris). |
| Enregistrer sous… | `Ctrl+Shift+S` | Enregistre le projet sous un autre nom. |
| Importer STL / STEP… | `Ctrl+I` | Ajoute des fichiers au projet |
| Exporter en STL… | `Ctrl+E` | Objet actif ou objets visibles en STL (binaire), en mm. |
| Exporter en STEP… | `Ctrl+Shift+E` | Solide exact pour les pièces CAO ; pour un maillage : facettes, ou formes exactes reconnues (plans, cylindres…). |
| Exporter en 3MF / OBJ / PLY… | `Ctrl+Alt+E` | 3MF (impression 3D : unité et couleurs), OBJ (+ .mtl), PLY |
| Envoyer vers Silicast… |  | Ouvre l'objet actif dans Silicast (moule de manchon) |
| Quitter | `Ctrl+Q` | Ferme Atlas-Fab (propose d'enregistrer). |

## Édition

Annuler, dupliquer, placer l'objet.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Annuler | `Ctrl+Z` | Annule la dernière action (sans limite, réglable dans les Paramètres). |
| Rétablir | `Ctrl+Y` | Refait l'action annulée. |
| Dupliquer | `Ctrl+D` | Copie l'objet actif (avec sa matière et son arbre CAO). |
| Supprimer l'objet | `Del` | Retire l'objet actif de la scène (annulable). |
| Poser sur Z = 0 |  | Descend l'objet pour que son point le plus bas touche le sol. |
| Mettre droit et poser sur Z = 0 |  | La plus grande face plane (base coupée d'un moignon…) passe dessous, à plat sur Z = 0. Outil Déplacer › **Mettre à plat** : face cliquée ou peinte au pinceau, parallèle à XY, XZ ou YZ. |
| Centrer en X / Y |  | Centre l'objet sur l'origine dans le plan horizontal. |
| Appliquer la transformation |  | Intègre position / échelle dans le maillage |
| Convertir les unités… |  | Objet importé dans la mauvaise unité (pouces, mètres, cm…) : le remet en mm |

## Sélection

Outils de la vue 3D et sélection de faces. Les touches entre crochets sont les raccourcis.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Navigation | `Esc` | Clic gauche : choisir un objet / une face · clic droit : déplacer · molette + clic droit : tourner · molette : zoom |
| Pinceau | `B` | Clic gauche : peindre la sélection · Ctrl : retirer · molette + clic droit : tourner la vue |
| Zone lisse | `R` | Clic : sélectionne la zone continue jusqu'aux arêtes vives · Ctrl : retirer |
| Courbe | `C` | Clic : ajouter un point · glisser un point : le déplacer · Maj+clic : insérer · Ctrl+clic sur un point : supprimer · Entrée : terminer |
| Mesurer | `M` | Distance / diamètre / angle par clics sur les objets, ou trou en 1 clic · Échap : terminer |
| Déplacer l'objet | `T` | Glisser un objet : il suit la souris (plan de la vue ou axe imposé dans les options) · une annulation par geste |
| Tourner l'objet | `O` | Glisser horizontalement : rotation autour du centre de l'objet (axe de la vue ou X / Y / Z) · Ctrl : par pas de 15° |
| Édition (sommets / arêtes / faces) | `Tab` | Sélection de sommets, arêtes ou faces et modification directe : G déplacer, E extruder, Suppr… |
| Déplacer les éléments (G) | `G` | Outil Édition : déplace la sélection à la souris |
| Extruder les faces (E) | `E` | Outil Édition : extrude les faces sélectionnées |
| Créer une face (F) | `F` | Outil Édition : face sur les sommets choisis (3 ou plus), orientée comme ses voisines ; bouche un petit trou |
| Pont entre deux bords |  | Outil Édition : relie deux suites d'arêtes (deux bords de trou, deux chaînes) par une bande de faces |
| Ajouter un sommet (clic) |  | Outil Édition : le clic suivant sur la pièce ajoute un sommet (sur une arête : l'arête est coupée ; dans une face : la face est coupée en trois) |
| Masquer la sélection |  | Sculpture : les faces sélectionnées deviennent protégées (grises) |
| Inverser le masque |  | Sculpture : protège tout le reste |
| Effacer le masque |  | Sculpture : plus aucune zone protégée |
| Terminer la courbe | `Return` | Le prochain clic avec l'outil Courbe commence une nouvelle courbe |
| Tout sélectionner | `Ctrl+A` | Sélectionne toutes les faces de l'objet actif. |
| Tout désélectionner | `Ctrl+Shift+A` | Vide la sélection. |
| Inverser la sélection | `Ctrl+Shift+I` | Sélectionne le reste de la pièce. |
| Agrandir | `Ctrl++` | Ajoute une rangée de faces autour de la sélection. |
| Réduire | `Ctrl+-` | Retire une rangée de faces au bord de la sélection. |
| Près d'un objet… |  | Sélectionne les faces à moins d'une distance d'un autre objet (ex. pied d'un ergot, zone de contact) ; remplacer, ajouter ou retirer. |

## Modifier

Opérations sur la pièce entière ou sur la sélection.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Décaler / coque… |  | Décalage exact de toute la pièce (champ de distance calculé sur GPU) : arêtes arrondies, jamais d'auto-intersection, résultat toujours fermé. |
| Percer… |  | Trou cylindrique au point visé (centre de la vue ou centre de la sélection). |
| Épaissir… |  | Agit sur la sélection, ou sur tout l'objet s'il n'y a pas de sélection. Épaisseur exactement constante (champ de distance), même sur une surface scannée bruitée. |
| Épaisseur variable (raccord)… |  | Épaissit toute la surface en une fois : la zone sélectionnée à une épaisseur, le reste à une autre, avec un raccord progressif (longueur mesurée sur la surface, ou angle ; profil droit, doux en S, creux ou bombé). Pas de marche ni de jointure. Sur une coque qui a déjà une marche (deux pièces épaissies puis réunies), la marche est trouvée seule et l'angle à son pied est arrondi. Le pinceau reste actif pendant le réglage pour corriger la zone. |
| Supprimer la sélection |  | Supprime les faces sélectionnées (la pièce devient ouverte). |
| Extraire la sélection |  | Copie les faces sélectionnées dans un nouvel objet (surface). |
| Échelle par paliers… |  | Réduit les sections perpendiculaires à l'axe palier par palier, autour de l'axe central de la pièce. La longueur le long de l'axe est conservée. |
| Symétrie… |  | Plan X / Y / Z passant par le centre de l'objet, l'origine ou une valeur. Cochez « nouvel objet » pour garder l'original (copie miroir). |
| Congés (arrondir les arêtes)… |  | Arrondit les arêtes vives au rayon donné (boule roulante). Avec une sélection (pinceau B sur les arêtes), seule cette zone change ; le reste garde sa géométrie exacte. |
| Couper par un plan… |  | Coupe exacte (Manifold) à une position tapée : la face de coupe est bouchée, la pièce reste fermée. « Les deux » sépare la pièce en deux objets (ex. deux demi-moules). |
| Transformer précisément… |  | Valeurs tapées, appliquées dans l'ordre : recentrage, rotations X → Y → Z autour du centre choisi, translation. Le résultat est exact (pas de glisser à la souris). |
| Prolonger jusqu'à un plan… |  | Chaque morceau (convexe) est étiré en ligne droite jusqu'au plan tapé : poches de démoulage, nervures jusqu'à une paroi… Les morceaux non convexes sont remplacés par leur enveloppe. |
| Marquage (image / texte)… | `Ctrl+M` | Grave ou embosse un PNG / un texte. Placé sur la sélection, sinon au centre de la vue |
| Aligner sur un autre objet… | `Ctrl+L` | Par axes de trous, points caractéristiques ou recalage des surfaces (ICP) |

## Courbes

Courbes 3D tracées sur la surface (outil Courbe, touche C), puis utilisées pour découper, sélectionner ou construire.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Découper selon la courbe… |  | Coupe le maillage exactement le long de la courbe (pas en escalier sur les arêtes). |
| Tube autour de la courbe… |  | Crée un nouvel objet : tube plein qui suit la courbe (repères sans torsion). |
| Anneau / bande le long de la courbe… |  | Bande de section rectangulaire / arrondie qui épouse la surface le long de la courbe (collerette, renfort, bourrelet, gorge…). |
| Extruder la zone fermée par la courbe… |  | Pousse (ou creuse) la zone enfermée par la courbe fermée, le long de la normale. |
| Sélectionner la zone fermée |  | La zone enfermée par la courbe fermée devient la sélection (le maillage est découpé exactement le long de la courbe). Avec plusieurs courbes sur la pièce : cliquez la zone voulue, par exemple la bande entre deux courbes. |

## Maillage

Nettoyage et remaillage de scans.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Réparer… |  | Supprime doublons, faces nulles, arêtes non-manifold ; réoriente les normales. |
| Remplir les trous… |  | Bouche les trous du maillage (taille maximale réglable), surface raccordée en douceur. |
| Lissage… |  | Conseil : raffiner (0,5–1 mm) avant de lisser, puis simplifier. |

## Remaillage

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Uniformiser… |  | Remaillage isotrope : triangles de taille régulière (utile avant lissage ou sculpture). |
| Raffiner… |  | Subdivise les triangles plus grands que la taille donnée, sans changer la forme. |
| Simplifier… |  | Réduit le nombre de triangles avec un écart maximal garanti à la forme d'origine. |
| Quadrangles + SubD… |  | Pour les formes organiques : remaille en quadrangles réguliers puis lisse par subdivision Catmull-Clark. La forme s'arrondit légèrement (arêtes vives adoucies). |

## Booléens

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Union… |  | Calcul exact des intersections (Manifold) : résultat fermé, sans auto-intersection, zone de coupe maillée. |
| Différence… |  | Calcul exact des intersections (Manifold) : résultat fermé, sans auto-intersection, zone de coupe maillée. |
| Intersection… |  | Calcul exact des intersections (Manifold) : résultat fermé, sans auto-intersection, zone de coupe maillée. |

## Impression

Préparer la pièce pour l'impression 3D.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Préparer l'impression (orientation, surplombs)… | `Ctrl+P` | Orientation automatique (le moins de support), surplombs colorés, taille du plateau, volume de matière |
| Creuser avec trous de vidange… |  | Évide la pièce (moins de matière, moins de temps, moins de déformation) et perce des trous pour vider la résine ou la poudre. À faire après l'orientation : les trous vont dans le fond. |
| Ouvrir dans le trancheur (PrusaSlicer…) | `Ctrl+Shift+P` | Exporte les objets visibles en 3MF et les ouvre dans le trancheur (supports, réglages d'impression). Trancheur : Paramètres › Impression |

## Orthoprothèse

Déroulé guidé du scan à la pièce, rectification, formes types.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Assistant d’orthoprothèse… |  | Étape par étape : import, nettoyage, alignement, rectification, épaisseur, export |
| Rectification par zones… | `Ctrl+Shift+R` | Grossir / rétrécir des zones en % (radial) ou en mm, avec transition douce |
| Bibliothèque de formes et modèles… | `Ctrl+Shift+B` | Formes paramétriques (base, pièces pratiques, orthoprothèse) et vos modèles enregistrés |
| Ajouter l'objet actif à la bibliothèque… |  | Enregistre l'objet dans « Mes modèles », réutilisable dans tout projet |

## CAO

Pièces paramétriques sur solides exacts (OpenCASCADE). Voir aussi la section Atelier d'esquisse plus bas.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Nouvelle esquisse… | `Ctrl+K` | Atelier CAO : esquisse paramétrique (contraintes, cotes) sur un plan ou sur la face cliquée |
| Esquisse sur la face (cliquée ou sélectionnée) | `Ctrl+Shift+F` | Pose une esquisse sur la face cliquée (outil Navigation) ou sur les faces sélectionnées au pinceau. |
| Modifier l'esquisse choisie |  | Rouvre l'esquisse choisie dans le panneau CAO ; les pièces qui l'utilisent sont recalculées. |
| Extrusion… |  | Profil fermé d'une esquisse poussé sur une distance (dans un sens, les deux, ou symétrique), avec dépouille ; nouvelle pièce ou ajout. |
| Poche (enlèvement extrudé)… |  | Enlève de la matière : profil extrudé jusqu'à une profondeur ou à travers tout. |
| Révolution… |  | Profil tourné autour d'un axe (ligne de construction de l'esquisse ou axe X / Y), angle au choix. |
| Rainure (enlèvement par révolution)… |  | Enlève de la matière par révolution (gorge, rainure de joint). |
| Perçage… |  | Trous aux points de l'esquisse : simple, lamage, fraisage, taraudé (M2–M20) |
| Congé 3D… |  | Arrondit les arêtes cliquées d'une pièce CAO (rayon exact) |
| Chanfrein 3D… |  | Chanfreine les arêtes cliquées d'une pièce CAO |
| Coque… |  | Évide la pièce en gardant une épaisseur ; les faces cliquées sont ouvertes |
| Répétition / symétrie 3D… |  | Copies de fonctions (trous, bossages…) en ligne, grille, cercle ou symétrie |
| Plan de construction… |  | Plan décalé, incliné, par 3 points ou sur une face : support d'esquisses |
| Variables de conception… | `Ctrl+Alt+V` | Dimensions nommées (L, e…) utilisables dans les cotes et les fonctions |
| Importer un DXF (nouvelle esquisse)… |  | Dessin 2D (LibreCAD, AutoCAD, Inkscape…) -> esquisse contraignable, prête à extruder |
| Exporter l'esquisse en DXF… |  | Esquisse choisie -> DXF R12 (découpe laser, fraisage, autre CAO) |
| Propriétés de masse… | `Ctrl+Alt+M` | Matière, masse, centre de gravité, inertie |
| Mise en plan (PDF / DXF)… | `Ctrl+Alt+P` | Vues de face, dessus, gauche et isométrique, cotes, cartouche |
| Assemblage (contraintes)… |  | Plaquer, aligner, axes confondus entre pièces ; export STEP de l'ensemble |
| Nomenclature… |  | Liste des pièces visibles : quantités, matières, masses (CSV) |

## Analyse

Mesurer et contrôler.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Analyse par sections… | `Ctrl+Shift+K` | Aire, périmètre et étendue des coupes le long d'un axe |
| Interférences / jeu entre 2 objets… | `Ctrl+Shift+J` | Volume commun (affiché en rouge) ou jeu minimal s'ils ne se touchent pas |
| Comparer à une référence (rapport)… | `Ctrl+Shift+Q` | Écarts colorés selon une tolérance, statistiques et rapport PDF (contrôle d'un scan ou d'une pièce imprimée face à la CAO) |
| Carte des distances… |  | Colore l'objet actif selon sa distance à un autre objet (rouge = pénètre, bleu = écarté) |
| Diagnostic du maillage… | `Ctrl+Shift+D` | Trous, non-manifold, normales, doublons, auto-intersections, parois fines : montrés sur la pièce, réparés en un clic |
| Épaisseur de paroi… | `Ctrl+Shift+T` | Colore la pièce selon l'épaisseur locale (rouge = sous le minimum) |
| Reconnaître les formes… |  | Colore la pièce par forme reconnue (plan, cylindre, cône, sphère, tore) et donne les diamètres : ce que l'export STEP « Formes exactes » écrira |
| Garder la cote mesurée | `Ctrl+Shift+M` | Outil Mesurer : garde la dernière mesure comme cote, rattachée à l'objet (onglet Cotes : liste, CSV) |
| Effacer l'analyse |  | Retire les couleurs et repères d'analyse de la vue. |

## Affichage

Vues, grille, modes de rendu.

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Tout afficher | `F` | Cadre toutes les pièces visibles. |
| Vue de dessus | `7` | Regarde depuis +Z. |
| Vue de face | `1` | Regarde depuis −Y. |
| Vue de côté | `3` | Regarde depuis +X. |
| Vue isométrique | `0` | Vue avant-droite-dessus (vue d'accueil du cube). |
| Grille au sol | `Ctrl+Shift+G` | Grille sur Z = 0, graduée en mm ; le pas suit le zoom (1, 10, 100 mm…) |
| Plateau d'impression |  | Rectangle aux dimensions de l'imprimante (Impression › Préparer), centré sur l'origine : la pièce tient-elle ? |
| Afficher les cotes |  | Cotes gardées avec l'outil Mesurer (« Garder la cote »), affichées dans la vue |
| Cube de vue |  | Cube d'orientation en haut à droite : clic sur une face, une arête ou un coin |
| Solide | `Alt+1` | Rendu ombré. |
| Solide + arêtes du maillage | `Alt+2` | Rendu ombré avec les triangles visibles. |
| Fil de fer | `Alt+3` | Arêtes seulement. |
| Rayons X (transparent) | `Alt+4` | Pièces translucides pour voir à travers. |
| Projection orthogonale | `5` | Bascule perspective / orthogonale (sans déformation, pour mesurer à l'œil) |

## Aide

| Commande | Raccourci | Ce qu'elle fait |
|---|---|---|
| Visite guidée |  | Les 5 endroits à connaître : ruban, vue et souris, Scène, Historique, Aide |
| Ouvrir le dossier des journaux |  | Journal des calculs et des erreurs (utile pour comprendre un problème) |
| À propos d'Atlas-Fab… |  | Version, bibliothèques et licences, dossier des journaux. |
| Paramètres… | `Ctrl+,` | Souris, affichage, panneaux, sauvegarde automatique, annulation |
| Aide | `F1` | Guide d'Atlas-Fab et raccourcis |

## Atelier d'esquisse

**CAO › Nouvelle esquisse** (Ctrl+K) ouvre l'éditeur 2D sur un plan (XY, XZ, YZ, décalé, plan de
construction, ou face de la pièce). Les esquisses sont paramétriques : on dessine à peu près, puis les
contraintes et les cotes fixent la forme. Le bandeau indique le nombre de degrés de liberté restants
(« Entièrement contrainte » quand tout est fixé).

### Outils de dessin

| Outil | Touche | Usage |
|---|---|---|
| Sélection | `S` | Choisir, glisser un point ou un élément |
| Ligne / polyligne | `L` | Clics successifs ; double-clic ou Échap pour finir |
| Rectangle | `R` | Deux coins |
| Cercle | `C` | Centre puis rayon |
| Arc (centre, début, fin) | `A` | Trois clics |
| Arc 3 points | `Maj+A` | Début, fin, point de passage |
| Oblong | `O` | Rainure à bouts ronds |
| Polygone régulier | `P` | Centre puis sommet ; nombre de côtés réglable |
| Point | `.` | Points de perçage, repères |
| Spline | `Maj+S` | Courbe libre par points, ouverte ou fermée |
| Ellipse | `E` | Centre, grand axe, petit axe |
| Texte | `T` | Police, hauteur, gras, angle ; extrudable |

### Outils de modification

| Outil | Touche | Usage |
|---|---|---|
| Congé 2D | `F` | Clic sur un coin, rayon |
| Chanfrein 2D | `Maj+F` | Clic sur un coin, distance |
| Ajuster | `X` | Coupe le morceau cliqué entre deux intersections |
| Prolonger | `Maj+X` | Prolonge une ligne jusqu'à l'élément suivant |
| Décaler | | Copie parallèle de la sélection |
| Symétrie | | Par rapport à une ligne de construction |
| Répétition | | Linéaire ou circulaire |
| Projeter une pièce | | Arêtes d'une pièce 3D en référence pour s'y accrocher et coter |

### Contraintes et cotes

- **12 contraintes** : coïncident, horizontal, vertical, parallèle, perpendiculaire, égal, tangent, point sur
  objet, milieu, concentrique, symétrique, fixe.
- **10 cotes** : distance alignée, horizontale, verticale, perpendiculaire (point–ligne), entre lignes
  parallèles, entre centres, longueur, rayon, diamètre, angle.
- **Double-clic sur une cote** pour changer sa valeur. On peut taper une **expression** avec les variables de
  conception (`L/2`, `e*4`…) : la cote affiche alors « = expression » et suit la variable.
- Une ligne en **construction** (case « Construction ») sert d'axe ou de repère sans faire partie du profil.

### DXF

- **DXF…** (dans l'éditeur) ou **CAO › Importer un DXF** : lignes, arcs, cercles, polylignes à arrondis,
  splines, ellipses, textes, blocs ; unités converties en mm. Atlas-Fab propose de figer le dessin importé ou de
  le laisser libre pour le contraindre.
- **→ DXF** : exporte l'esquisse en DXF R12, lu par tous les logiciels (découpe laser, fraisage, autre CAO).

## Pinceaux de sculpture

Outil **Pinceau** (`B`), type choisi dans le panneau d'options. `[` et `]` changent la taille ; **Ctrl**
inverse l'effet ; chaque trait s'annule avec Ctrl+Z.

| Pinceau | Effet |
|---|---|
| Sélection | Peint la sélection de faces (Ctrl : retirer) |
| Masque | Protège une zone (en gris) : les pinceaux de sculpture ne la modifient plus (Ctrl : effacer) |
| Lisser | Adoucit le relief : bosses, marches, bruit de scan |
| Gonfler | Pousse la surface le long de ses normales (Ctrl : dégonfler) |
| Tirer | Ajoute de la matière (bosse) selon la normale moyenne (Ctrl : creuser) |
| Creuser | Enlève de la matière (Ctrl : tirer) |
| Aplatir | Ramène la zone sur son plan moyen (Ctrl : accentuer le relief) |
| Pincer | Resserre la matière vers le centre du trait, arêtes plus vives (Ctrl : écarter) |

Options : intensité, atténuation (douce, linéaire, constante, pointue) et **symétrie** X / Y / Z.

## Souris et clavier

| Geste | Effet |
|---|---|
| Clic droit + glisser | Déplacer la vue |
| Molette enfoncée + clic droit | Tourner la vue |
| Molette | Zoom (vers le pointeur) |
| Cube de vue (en haut à droite) | Clic sur une face, une arête ou un coin : vue correspondante ; flèches pour pivoter |
| `Échap` | Revenir à l'outil Navigation / annuler l'outil en cours |
| `F` | Tout afficher |
| `1` `3` `7` `0` `5` | Vues face, côté, dessus, isométrique ; bascule perspective / orthogonale |
| `F1` | Aide intégrée |

Les boutons de la souris se règlent dans **Paramètres** (Ctrl+,) › Souris.

Outil **Édition** (`Tab`) : `G` déplacer la sélection, puis `X` / `Y` / `Z` pour bloquer un axe, `N` pour la
normale, des chiffres pour une valeur exacte, clic ou Entrée pour valider, Échap pour annuler ; `E` extrude
les faces, `F` crée une face sur les sommets choisis ; **Pont** relie deux bords choisis en mode Arêtes.

## Panneaux

| Panneau | Contenu |
|---|---|
| **Scène** | Liste des objets (visibilité, couleur, opacité), informations (dimensions, volume, fermé ou non), courbes 3D de l'objet. **Ctrl / Maj + clic** sélectionne plusieurs objets ; **clic droit** : afficher, cacher, afficher seulement la sélection, grouper, sortir du groupe, union / différence / intersection de tous, fusionner, dupliquer, supprimer. Un **groupe** apparaît sous une ligne en gras : sa case cache ou montre tout le groupe, un clic sélectionne tous ses objets |
| **Options** (à droite) | Réglages de l'outil en cours : pinceau, édition, mesure, coupe… |
| **Atelier CAO** | Esquisses, arbre de construction de la pièce (renommer, désactiver, réordonner, modifier), fonctions sur la pièce active, plans de construction, variables |
| **Historique** | Toutes les étapes, avec retour à n'importe quelle étape et **rejeu** d'une opération avec d'autres réglages |
| **Cotes** | Cotes gardées avec l'outil Mesurer : liste, export CSV, reprises dans le rapport de comparaison |
