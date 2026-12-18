<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-magni — exécuteur mécanique Hermod

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Portail documentaire](https://hermod-engine.github.io/.github/)

> Préversion : `dsh-hermod@0.1.0` est publié sur npm au sein du bundle Hermod.

Magni transforme la carte électronique en réalité mécanique : un boîtier autour du vrai modèle STEP, des ouvertures pour les connecteurs, des contrôles B-rep de contenance et d'interférence, des maillages 3D pour le canevas, une analyse de tolérance, des contrôles FEA et thermiques consultatifs et des plans mécaniques.

## Ce qu'il fait pour vous

- **Génère un vrai boîtier.** Lit la boîte englobante du STEP de carte, construit un boîtier ouvert avec parois, fond, jeu et entretoises configurables, découpe des ouvertures rectangulaires pour les connecteurs ou des tableaux de fentes de ventilation, et peut ajouter une plaque de couvercle plate (avec fentes de ventilation supérieures en option) — en échouant avec les dimensions requises si le boîtier ne tient pas dans l'enveloppe.
- **Vérifie que la carte tient réellement.** Les contrôles B-rep vérifient la contenance dans la cavité, l'exclusion mutuelle entre pièces et obstacles, avec régions d'interférence exactes. Les contrôles de jeu AABB sont marqués confiance moyenne.
- **Montre et localise les problèmes.** Exporte des maillages tessellés (assemblages multi-pièces pris en charge) avec réduction de détail automatique dans un budget de sortie, plus décalages par pièce et boîtes d'interférence exactes pour le surlignage 3D et vue de dessus.
- **Tolérance et contraintes physiques souples.** `magni_tolerance_check` calcule la pile linéaire au pire cas face à une exigence, avec RSS en référence (confiance élevée, sans CAD). `magni_fea_check` (poutre linéaire statique FEM, confiance moyenne) et `magni_thermal_check` (résistance thermique 1-D, confiance faible) sont consultatifs et renvoient toujours leur confiance.
- **Produit des plans** en projection SVG (`iso`, `front`, `top`, `side`) via CadQuery HLR, et un diagnostic d'environnement.

## Architecture en un coup d'œil

[![Pipeline mécanique Magni](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.fr.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.fr.svg)

*Du STEP au boîtier, contrôles B-rep, maillages, preuves tolérance/FEA/thermique et plans via CadQuery et OCP.*

## L'utiliser depuis le canevas

Dans le canevas Hermod :

- L'onglet de conception produit construit le boîtier autour de la carte générée et affiche cavité, supports, ouvertures de connecteurs, fentes de ventilation et couvercle optionnel.
- Le point de contrôle mécanique lance le vrai contrôle B-rep de contenance face à la cavité du contrat et au STEP.
- « Localiser » une preuve surligne les boîtes d'interférence et ouvre la vue 3D / dessus PCB du maillage réel.
- Les données facultatives de tolérance, FEA et thermique produisent des preuves consultatives, jamais des portes dures isolées.

## Outils

| Outil | Résultat |
| --- | --- |
| `magni_check_environment` | Disponibilité et versions CadQuery/OCP |
| `magni_generate_enclosure` | STEP de boîtier, limites intérieure/extérieure, supports, ouvertures, fentes de ventilation, volume, taille |
| `magni_geometry_check` | Résultats B-rep de contenance/exclusion/obstacles et régions d'interférence |
| `magni_interference_check` | Jeux et interférences AABB par paire (confiance moyenne) |
| `magni_export_mesh` | Maillage triangulaire avec décalages et boîtes par pièce |
| `magni_export_drawing` | Plan mécanique SVG (`iso`, `front`, `top`, `side`) |
| `magni_tolerance_check` | Pile linéaire au pire cas, référence RSS, marges par dimension |
| `magni_fea_check` | Contrôle souple poutre linéaire statique FEM (confiance moyenne) |
| `magni_thermal_check` | Contrôle souple résistance thermique 1-D (confiance faible) |

## Configuration

| Champ | Défaut | Description |
| --- | --- | --- |
| `pythonPath` | Windows `python` ; macOS/Linux `python3` | Interpréteur Python ; `HERMOD_PYTHON` prioritaire. CadQuery conseillé dans le venv du dépôt (POSIX `.venv/bin/python`, Windows `.venv\Scripts\python.exe`) |
| `scriptsDir` | `scripts/` du paquet | Répertoire des scripts Python |
| `timeoutMs` | `30000` | Délai maximal par script |
| `maxOutputBytes` | `1048576` | Limite de capture stdout |

## Limites

- Nécessite CadQuery 2.8 ; sans lui, les contrôles renvoient `CADQUERY_MISSING`, jamais un faux succès.
- FEA et thermique sont des modèles consultatifs simplifiés avec niveau de confiance explicite ; ils ne remplacent pas une simulation multiphysique complète.
- Les enveloppes de connecteurs sont nominales ; générez carte et boîtier ensemble pour des ouvertures cohérentes.
- Les boîtiers générés sont des coques rectangulaires ouvertes, pas des boîtiers de consommation finis et manufacturables tels quels.

## Développement

```sh
cd dsh-hermod-magni
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

Voir [État et limites](https://github.com/Hermod-Engine/.github/blob/main/docs/status.fr.md) et le [portail documentaire](https://hermod-engine.github.io/.github/).
