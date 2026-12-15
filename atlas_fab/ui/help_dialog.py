"""Aide d'Atlas-Fab (F1) : prise en main, navigation, flux de travail courants, et la liste des raccourcis lue
directement dans les commandes de l'appli (toujours à jour)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout

GUIDE = """
<h2 style='color:#9d90ef'>Atlas-Fab — modeleur STL / STEP</h2>
<h3>Prise en main</h3>
<ol>
<li><b>Importer</b> (Ctrl+I) ou glisser un STL / STEP dans la fenêtre.</li>
<li>Choisir l'objet dans la liste <i>Scène</i> ou d'un clic gauche dans la vue.</li>
<li>Lancer une commande depuis le <b>ruban</b> : le dialogue montre le résultat en direct (en transparence)
pendant le réglage ; « OK » l'applique.</li>
<li><b>Annuler</b> Ctrl+Z, <b>Rétablir</b> Ctrl+Y. L'onglet <i>Historique</i> permet de revenir d'un clic à
n'importe quelle étape ; un <b>double-clic</b> sur une opération réglable (icône crayon) la refait avec d'autres
réglages et recalcule les étapes suivantes.</li>
<li><b>Enregistrer</b> le projet (.atlas, Ctrl+S) ou <b>exporter</b> en STL (Ctrl+E) / STEP (Ctrl+Maj+E).</li>
</ol>
<h3>Navigation dans la vue 3D</h3>
<p>Clic droit glissé : déplacer · molette (clic) + clic droit : tourner · molette : zoom.
<b>Cube de vue</b> en haut à droite : clic sur une face, une arête ou un coin = vue correspondante (animée) ;
glisser le cube = tourner ; maison = vue iso + tout voir ; cadre = tout voir ; flèches = tourner de 90° ou
passer à la face voisine. Affichage › Grille (Ctrl+Maj+G), Plateau d'impression, Cotes.
Personnalisable dans <b>Paramètres › Souris</b>.</p>
<h3>Flux courants</h3>
<ul>
<li><b>Réparer un scan</b> : Analyse › Diagnostic, puis « Tout réparer » ; Maillage › Trous si besoin.</li>
<li><b>Travailler une zone</b> : Sélection › Pinceau (B) ou Zone lisse (R), puis Supprimer / Extraire /
Lisser — les opérations n'agissent que sur la sélection.</li>
<li><b>Booléens</b> : choisir le premier objet, Maillage › Union / Différence / Intersection, puis le second.</li>
<li><b>Vers la CAO</b> : Analyse › Formes (plans, cylindres, congés reconnus), puis Exporter STEP
« Formes exactes ».</li>
<li><b>Pièce neuve</b> : CAO › Esquisse, puis Extrusion / Poche / Révolution — ou Accueil › Bibliothèque
(formes paramétriques, vos modèles).</li>
<li><b>Pièce CAO paramétrique</b> : Atelier CAO › Arbre de construction : double-clic pour modifier une fonction,
« Modifier l'esquisse » puis double-clic sur une cote pour changer une dimension — la pièce est recalculée.
Clic droit : renommer, désactiver, monter / descendre, supprimer.</li>
<li><b>Esquisse</b> : Ajuster (X) coupe le morceau cliqué entre deux intersections, Prolonger (Maj+X),
Chanfrein (Maj+F), Décaler / Symétrie (axe = ligne de construction) / Répétition sur la sélection ;
Projeter les arêtes d'une pièce pour s'y accrocher et coter.</li>
<li><b>Perçage</b> : esquisse sur la face (points aux centres des trous), puis CAO › Perçage : vis M2–M20,
lamage, fraisage, taraudé. <b>Congé / Chanfrein / Coque</b> : sélectionner la pièce, lancer la fonction, puis
cliquer les arêtes (ou les faces à ouvrir) dans la vue. <b>Répétition</b> : ligne, grille, cercle ou symétrie
des fonctions cochées.</li>
<li><b>Variables</b> (Ctrl+Alt+V) : L = 60, e = L / 20… ; tapez « L/2 » dans une cote ou un réglage : la pièce
suit quand la variable change. <b>Plans de construction</b> : décalé, incliné, 3 points ou face ; une esquisse
posée dessus le suit.</li>
<li><b>DXF</b> : CAO › Importer un DXF (ou bouton « DXF… » dans l'éditeur d'esquisse) : lignes, arcs, cercles,
polylignes arrondies, splines, ellipses, textes, blocs ; unités converties en mm. « → DXF » exporte l'esquisse
(R12, lu partout : découpe laser, fraisage).</li>
<li><b>Propriétés de masse</b> (Ctrl+Alt+M) : choisir la matière (gardée avec la pièce), masse, centre de gravité
(point rose dans la vue), inertie ; exact sur les pièces CAO / STEP. <b>Mise en plan</b> (Ctrl+Alt+P) : vues de
face, dessus, gauche (projection européenne) et isométrique, lignes cachées, cotes, Ø des perçages, cartouche ;
PDF ou DXF.</li>
<li><b>Assemblage</b> : CAO › Assemblage, cliquer une face de la pièce fixe puis une face de la pièce à déplacer :
Plaquer, Aligner (avec décalage) ou Axes confondus (trou / arbre). « Recaler tout » après une modification ;
Nomenclature (CSV) et export STEP de l'ensemble (une pièce nommée par objet).</li>
<li><b>Orthoprothèse</b> : onglet Orthoprothèse › Assistant (import → nettoyage → alignement → rectification →
épaisseur → export). <b>Rectification par zones</b> : zones depuis une courbe fermée ou la sélection,
+3 % (radial) ou −5 mm (normal), transition douce. <b>Zone entre deux courbes</b> : dessinez les deux bords,
Courbes › Choisir zone, cliquez la bande puis Entrée.</li>
<li><b>Imprimer</b> : Impression › Préparer (orientation, surplombs), puis <b>Trancheur</b> : les objets visibles
s'ouvrent dans PrusaSlicer (ou autre) pour les supports et le tranchage.</li>
<li><b>Épaisseur variable</b> : sélectionnez la zone épaisse, puis Modifier › Ép. variable : deux épaisseurs et un
raccord progressif (longueur ou angle, profil) en une seule fois, sans marche à la jonction.</li>
<li><b>Plusieurs objets</b> : liste Scène, Ctrl / Maj + clic, puis clic droit : cacher, supprimer, grouper,
union / différence / intersection de tous, fusionner. Un groupe se cache ou se sélectionne d'un clic.</li>
<li><b>Cotes</b> : Mesurer (M), puis « Garder la cote » (Ctrl+Maj+M) ; panneau Cotes : liste, CSV, ajoutées au
rapport de comparaison.</li>
<li><b>Sculpter</b> : Pinceau › Gonfler, Aplatir… ; Symétrie X / Y / Z ; pinceau Masque pour protéger une zone.</li>
</ul>
<h3>Si un calcul est long</h3>
<p>Le bouton <b>Arrêter</b> de la fenêtre de calcul l'interrompt sans fermer Atlas-Fab. En cas de souci, le journal
(Paramètres › Journaux) indique ce qui s'est passé.</p>
"""


class HelpDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Aide d'Atlas-Fab")
        self.resize(720, 640)
        lay = QVBoxLayout(self)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Chercher une commande ou un raccourci…")
        self.find.setClearButtonEnabled(True)
        lay.addWidget(self.find)
        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(True)
        lay.addWidget(self.view)
        row = QHBoxLayout()
        for key in ("tour", "about"):
            a = win.a.get(key) if hasattr(win, "a") else None
            if a is not None:
                b = QPushButton(a.icon(), a.text().replace("&", "").rstrip("…"))
                b.clicked.connect(lambda _=False, act=a: (self.close(), act.trigger()))
                row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.rows = []
        seen = set()
        for a in win.actions():
            sc = [k.toString(QKeySequence.NativeText) for k in a.shortcuts() if not k.isEmpty()]
            text = a.text().replace("&", "").rstrip("…")
            if not text or text in seen:
                continue
            seen.add(text)
            tip = (a.statusTip() or "").replace("<", "&lt;")
            self.rows.append((text, " / ".join(sc), tip))
        self.rows.sort(key=lambda r: (r[1] == "", r[0].lower()))
        self.find.textChanged.connect(self._render)
        self._render("")
        self.find.setFocus(Qt.OtherFocusReason)

    def _render(self, q: str):
        q = q.strip().lower()
        rows = [r for r in self.rows if not q or q in (" ".join(r)).lower()]
        table = "".join(f"<tr><td><b>{t}</b></td><td style='color:#b9b0f0'>{k}</td>"
                        f"<td style='color:#aaa'>{d}</td></tr>" for t, k, d in rows)
        html = ("" if q else GUIDE) + ("<h3>Commandes et raccourcis</h3><table cellspacing=6>" + table + "</table>"
                                         if rows else "<p>Aucune commande ne correspond.</p>")
        self.view.setHtml(html)
