# Atlas-Fab — questions fréquentes

## Généralités

**Atlas-Fab est-il gratuit ?**
Oui. C'est un logiciel libre sous licence GNU GPL v3 : vous pouvez l'utiliser, y compris pour un usage
professionnel, le modifier et le redistribuer, à condition de garder la même licence et la mention d'auteur.

**Sur quels systèmes fonctionne-t-il ?**
Windows 10 / 11 (64 bits), avec Python 3.12. Linux et macOS ne sont pas testés : le code est en Python et
Qt, il devrait fonctionner, sans garantie.

**Faut-il une carte graphique puissante ?**
Non. Une carte graphique NVIDIA accélère les calculs de distance (épaissir, décaler, congés), mais tout
fonctionne sur le processeur, avec les mêmes résultats.

**L'interface existe-t-elle en anglais ?**
Pas pour l'instant : l'interface et l'aide sont en français.

**Mes fichiers sont-ils envoyés quelque part ?**
Non. Atlas-Fab fonctionne entièrement sur votre ordinateur, sans compte ni connexion. Il n'envoie rien.

## Fichiers

**Quels formats sont pris en charge ?**
Lecture : STL, STEP, OBJ, PLY, 3MF, DXF (esquisses), projet `.atlas`.
Écriture : STL, STEP, OBJ, PLY, 3MF, DXF, PDF (mise en plan, rapport de contrôle), CSV (cotes, masse,
nomenclature).

**Ma pièce importée est minuscule ou géante.**
Elle a été enregistrée dans une autre unité (pouces, mètres, cm). **Accueil › Unités** la remet en mm.

**Le STEP exporté depuis un scan est-il « vraiment » CAO ?**
Une pièce conçue dans l'atelier CAO sort en solide exact. Un maillage (scan) sort en facettes, ou en
**formes exactes reconnues** (plans, cylindres, cônes, sphères) quand l'option est choisie : utile pour une
pièce mécanique scannée, pas pour une forme organique.

**Que contient un projet `.atlas` ?**
Tout : objets, positions, couleurs, courbes, esquisses, arbre CAO, variables, plans, contraintes
d'assemblage, matières, cotes et réglages de vue. Un seul fichier.

**Atlas-Fab a planté, ai-je perdu mon travail ?**
Normalement non : une sauvegarde automatique est faite régulièrement, et Atlas-Fab propose de la recharger au
démarrage suivant. Le journal (**Aide › Ouvrir le dossier des journaux**) aide à comprendre le problème.

## Sélection et modification

**Une opération agit sur toute la pièce alors que je voulais une zone.**
La plupart des opérations agissent sur la **sélection**, ou sur toute la pièce sans sélection. La fenêtre
de l'opération indique « Zone : … » : vérifiez-la avant d'appliquer.

**Comment sélectionner la bande entre deux courbes ?**
Tracez les deux bords avec l'outil Courbe (C), puis **Courbes › Choisir zone** et cliquez la bande : elle
est sélectionnée aussitôt. Ctrl ou Maj + clic ajoute une autre zone, Échap annule.

**Comment agir sur plusieurs objets à la fois ?**
Dans la liste **Scène**, Ctrl ou Maj + clic pour en choisir plusieurs, puis clic droit : cacher, supprimer,
grouper, union, différence, intersection, fusion… Chaque action s'annule en un seul Ctrl+Z.

**Des petites zones noires apparaissent sur ma pièce.**
Ce sont des plis : des bouts de surface froissés ou retournés (on voit leur dos). **Maillage › Plis** les
enlève et rebouche proprement ; **Réparer** le fait aussi automatiquement.

**Comment voir où passe le plan de coupe ?**
**Modifier › Couper** affiche le plan en orange dans la vue pendant le réglage ; la flèche indique le côté +.

**Les boutons de l'outil Édition sont grisés.**
Ils s'activent dès que des sommets, arêtes ou faces sont sélectionnés (clic, Maj+clic ou rectangle dans la
vue). Une sélection faite au pinceau compte aussi.

**Comment avoir une zone plus épaisse sans marche à la jonction ?**
Au lieu d'épaissir deux morceaux séparément puis de les réunir : sélectionnez la zone épaisse sur la peau
(pinceau, ou zone entre deux courbes), puis **Modifier › Ép. variable**. Épaisseur de la zone, épaisseur
ailleurs, longueur (ou angle) et profil du raccord : tout est fait en une fois, sans jointure.
Si la pièce a déjà sa marche (deux morceaux épaissis puis réunis), lancez **Ép. variable** sans rien
sélectionner : la marche est trouvée seule (zone épaisse en orange, épaisseurs pré-remplies) et l'angle à son
pied est arrondi sur la longueur choisie. Pas besoin de peindre précisément : le bord de zone est lissé, et le
pinceau reste actif pendant le réglage pour corriger.

**Comment boucher un trou ou relier deux bords à la main ?**
Outil **Édition** (`Tab`) : choisissez les sommets du bord puis **Créer une face** (`F`) ; pour deux bords,
passez en mode Arêtes, choisissez les deux bords puis **Pont**. **Ajouter un sommet** coupe une arête ou une
face à l'endroit cliqué. Pour un grand trou, **Maillage › Remplir les trous** reste plus rapide.

**Épaissir ou Décaler : quelle différence ?**
**Épaissir** transforme une surface (ou une zone) en paroi d'épaisseur constante. **Décaler / coque** agit
sur toute la pièce fermée : plus grosse, plus petite, ou creusée en coque.

**Comment annuler une opération faite il y a longtemps ?**
Onglet **Historique** : cliquez une étape pour revenir à ce moment, ou rejouez une opération avec d'autres
réglages ; les étapes suivantes sont recalculées.

## CAO

**Puis-je modifier une cote après coup ?**
Oui. Les pièces CAO gardent leur arbre de construction : modifiez une esquisse, une fonction ou une
variable, la pièce est recalculée. Les congés et perçages retrouvent leurs arêtes même si la pièce change
de taille.

**À quoi servent les variables de conception ?**
À nommer des dimensions (L = 60, e = L / 20…) et à les utiliser dans les cotes et les fonctions. Changer
`L` recalcule tout ce qui en dépend.

**La mise en plan est-elle une vraie mise en plan normalisée ?**
Elle produit les vues de face, de dessus, de gauche (projection européenne) et isométrique, avec lignes
cachées, cotes d'encombrement, diamètres des perçages et cartouche. Pour une cotation complète, exportez
en DXF et terminez dans un logiciel de dessin.

## Impression 3D

**Comment envoyer la pièce à mon trancheur ?**
**Impression › Trancheur** exporte les objets visibles en 3MF et ouvre PrusaSlicer (ou le trancheur choisi
dans les Paramètres).

**Ma pièce n'est pas « fermée » : est-ce grave ?**
Pour l'impression, oui : **Analyse › Diagnostic** montre les défauts et les répare en un clic
(**Maillage › Réparer**, **Remplir les trous**).

## Orthoprothèse

**Atlas-Fab est-il un logiciel médical ?**
**Non.** Ce n'est pas un dispositif médical : il n'est ni certifié ni validé pour un usage clinique. Il
fournit des outils de modélisation ; toute pièce destinée à un patient doit être contrôlée par une personne
qualifiée, qui en reste responsable.

**Que fait l'assistant d'orthoprothèse ?**
Il guide en 6 étapes : import du scan, nettoyage, alignement, rectification, épaisseur, export. Chaque
étape ouvre les bons outils ; rien n'est automatique sans votre accord.

**Quel lien avec Silicast ?**
[Silicast](https://github.com/VoxJusticia/silicast) fabrique le moule d'un manchon à partir d'un moignon.
**Fichier › Envoyer vers Silicast** lui transmet la pièce active, et Silicast renvoie ses pièces dans Atlas-Fab.

## Projet

**Qui a écrit Atlas-Fab ?**
Un projet personnel, publié sous le pseudonyme VoxJusticia. Le code a été écrit par une IA (Claude Code,
d'Anthropic) à partir de mes consignes, de mes essais et de mes retours.

**Puis-je signaler un bug ou proposer une idée ?**
Oui, par une issue sur le dépôt. Il n'y a pas d'engagement de support : la réponse peut prendre du temps.

**Puis-je l'utiliser dans mon entreprise ou le vendre ?**
L'utiliser, oui, librement. Le redistribuer, modifié ou non, est permis sous la même licence GPL v3, code
source compris.

**Ma pièce n'est pas droite (base penchée).**
Accueil › **Mettre droit** : la plus grande face plane passe dessous, à plat sur Z = 0. Pour une autre face ou un
autre plan : outil **Déplacer** › *Mettre à plat* (cliquer la face, ou la peindre au pinceau, puis choisir XY, XZ
ou YZ). En **Assemblage**, une face de STL est lue sur toute sa zone plane ; on peut aussi la peindre au pinceau
(la fenêtre reste ouverte) puis « Prendre la face peinte ».

**Tourner d'un angle précis ?**
Outil **Tourner** : choisissez l'axe, tapez l'angle, **Tourner** (ou Entrée). Le déplacement exact est dans l'outil
**Déplacer** (ΔX, ΔY, ΔZ). Tout est appliqué aussitôt (Ctrl+Z pour annuler) ; « Appliquer la transformation »
l'intègre au maillage, ce qui est facultatif.

**Mon contour d'esquisse a l'air fermé, mais « 0 profil fermé ».**
Deux extrémités se touchent presque sans être reliées. L'esquisse les entoure en rouge (« ouvert ») : cliquez
**Refermer les contours ouverts** (panneau de droite). Les extrémités très proches sont fusionnées en un seul point,
les plus éloignées sont reliées par un segment. Ctrl+Z pour annuler.

**C'est lent avec un gros maillage (500 000 triangles et plus).**
Les infos de l'objet (arêtes ouvertes, volume) sont calculées une fois puis gardées : déplacer ou tourner la pièce
ne les recalcule plus. Pour travailler encore plus vite, faites une copie simplifiée (Maillage › Simplifier) pour
les essais, et gardez l'original pour le résultat final.

**Le bloc Vue (coupe, Inverser…) est coupé ou prend trop de place dans le ruban.**
Paramètres › *Bloc Vue du ruban* : à droite (il passe tout seul sur un second bandeau quand la place manque),
toujours sur un second bandeau, ou en **barre verticale à droite de la vue 3D**. La fenêtre peut toujours être
rétrécie : les bandeaux défilent si besoin.
