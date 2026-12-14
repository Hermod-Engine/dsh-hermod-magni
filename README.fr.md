<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-magni

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> Préversion : Hermod 0.1.0 est publié sur npm (`dsh-hermod@0.1.0` et sept paquets de plugins) ; la bêta peut toujours s'installer à partir d'archives locales.

Exécuteur mécanique Hermod. Node.js gère le cycle de vie du plugin DSH, la validation des paramètres et les E/S des processus enfants ; tous les calculs géométriques sont effectués dans `scripts/*.py`.

## Architecture

[![Pipeline de preuves mécaniques Magni](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.fr.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.fr.svg)

*Géométrie BRep, maillage et plans, plus tolérance/FEA/thermique avec niveaux de confiance explicites.*

## État actuel (Jalon 25-F : génération de boîtier)

| Outil | Rôle | Dépendances |
|---|---|---|
| `magni_check_environment` | Détecter CadQuery / OCP / FreeCAD / `freecadcmd` | Aucune |
| `magni_interference_check` | Confinement AABB, interférence avec obstacles, chevauchement de composants, vérification des dégagements | Bibliothèque standard Python uniquement |
| `magni_geometry_check` | Importer un STEP, vérification de confinement/interférence volumique BRep et vérification de dégagement AABB | CadQuery / OCP |
| `magni_generate_enclosure` | Construire un boîtier ouvert déterministe autour d'un STEP de carte dans l'enveloppe requise : parois, fond et quatre supports de carte | CadQuery / OCP |
| `magni_export_mesh` | Mailler un STEP unique ou un assemblage `parts` en maillage de rendu (sommets/indices/décalages par pièce/boîtes englobantes), avec réduction automatique de précision pour respecter la limite de sortie | CadQuery / OCP |
| `magni_fea_check` | FEM de poutre Euler-Bernoulli en statique linéaire : flèche, contrainte de flexion, coefficient de sécurité (contrainte souple, medium) | Bibliothèque standard Python uniquement |
| `magni_tolerance_check` | Empilement de tolérances déterministe : intervalle pire cas + référence RSS, intervalle d'exigence et marges | Bibliothèque standard Python uniquement |
| `magni_thermal_check` | Réseau de résistances thermiques 1D en régime permanent : élévation de température et limite de température (contrainte souple, low) | Bibliothèque standard Python uniquement |

`magni_geometry_check` renvoie, dans `details.interferenceRegions`, la boîte englobante exacte de l'intersection BRep de chaque paire en chevauchement (`{kind,a,b,volume,min,max}`), pour que le canevas localise les régions d'interférence.

CadQuery 2.8 est installé sur cette machine (venv Python 3.14), et `magni_check_environment` rapporte la version réelle ; s'il n'est pas installé, `magni_geometry_check` renvoie `CADQUERY_MISSING` structuré. `magni_interference_check` reste toujours disponible comme voie de repli conservatrice en l'absence de noyau CAD.

## Génération de boîtier (M25-F)

`magni_generate_enclosure` (`scripts/generate_enclosure.py`) importe le STEP réel de la carte, lit sa boîte englobante BRep et construit une coque rectangulaire ouverte autour :

- largeur/profondeur externes = largeur/profondeur de carte + 2 × `clearanceMm` + 2 × `wallThicknessMm` ;
- hauteur externe = `supportHeightMm` + `floorThicknessMm` + hauteur de carte + `clearanceMm` ;
- la cavité traverse la face supérieure : le résultat est une base ouverte, pas une boîte fermée ;
- quatre supports cylindriques (4 mm de diamètre, 3 mm de haut, retrait 4 mm par défaut) surélèvent la carte ;
- des `connectors[]` optionnels (`{id, kind?, edge, positionMm, widthMm, heightMm}`) découpent des ouvertures rectangulaires dans les parois depuis le dessus de la carte jusqu'à la hauteur du connecteur + `openingMarginMm` (à travers le haut ouvert si plus haut) et rapportent leurs boîtes d'ouverture.

Valeurs par défaut : `wallThicknessMm=2`, `clearanceMm=4`, `floorThicknessMm=2`, `supportDiameterMm=4`, `supportHeightMm=3`, `supportInsetMm=4`, `openingMarginMm=1`, toutes bornées. La coque doit tenir dans `envelope{min,max}` ; sinon l'outil renvoie `ENCLOSURE_ENVELOPE_TOO_SMALL` avec les dimensions requises et n'écrit aucun fichier. Erreurs d'ouverture : `ENCLOSURE_OPENING_OVERLAP` (ouvertures qui se chevauchent), `ENCLOSURE_CONNECTOR_OUTSIDE_BOARD` (connecteur hors du contour de carte), `ENCLOSURE_OPENING_OUT_OF_BOUNDS` (ouverture hors paroi) ; autres codes : `ENCLOSURE_SOURCE_MISSING`, `ENCLOSURE_EXPORT_FAILED`, `INVALID_ENCLOSURE_INPUT`, `CADQUERY_MISSING`. Sans connecteurs, la coque reste inchangée.

En cas de succès, `details` contient `enclosurePath` (absolu), `bytes`, `outer`, `interior`, `interiorSizeMm`, `outerSizeMm`, `boardBounds`, `fitsEnvelope`, `wallThicknessMm`, `clearanceMm`, `floorThicknessMm`, `supports[]`, `supportCount`, `connectors`, `openings[]`, `openingCount`, `volumeMm3` et `cadqueryVersion`. Heimdall écrit `interior` dans `contract.enclosure` : le contrôle de contenance existant `magni_geometry_check` consomme directement la cavité générée.

## Règles de vérification d'interférence (`aabb-keepout-v1`)

Entrée :

```json
{
  "components": [
    { "id": "J1", "kind": "connector", "min": [10, 10, 0], "max": [20, 15, 8], "clearance": 1 }
  ],
  "enclosure": {
    "interior": { "min": [0, 0, 0], "max": [100, 60, 30] },
    "obstacles": [{ "id": "rib-1", "min": [15, 0, 0], "max": [17, 30, 30] }]
  }
}
```

Codes d'erreur en sortie :

| Code d'erreur | Signification |
|---|---|
| `OUT_OF_ENCLOSURE` | Un composant n'est pas entièrement à l'intérieur de la cavité du boîtier |
| `ENCLOSURE_OVERLAP` | Un composant chevauche un obstacle tel qu'une nervure/un pilier |
| `COMPONENT_OVERLAP` | Deux composants se chevauchent |
| `CLEARANCE_VIOLATION` | Dégagement insuffisant entre un composant et un obstacle/un autre composant |
| `INVALID_GEOMETRY` | min/max n'est pas un `[x,y,z]` valide, ou min > max |

Les coordonnées sont en millimètres ; les faces en contact ne comptent pas comme chevauchement (détermination par epsilon). Le résultat inclut `details.violations`, ce qui facilite la présentation par Heimdall et la trace par Kvasir.

## Vérification géométrique STEP (`brep-step-v1`)

Entrée :

```json
{
  "parts": [
    { "id": "J1", "stepPath": "/tmp/j1.step", "clearance": 0.5 }
  ],
  "enclosure": {
    "interior": { "min": [0, 0, 0], "max": [100, 60, 30] },
    "obstacles": [{ "id": "rib-1", "min": [15, 0, 0], "max": [17, 30, 30] }]
  }
}
```

Règles :

| Vérification | Méthode | Confiance |
|---|---|---|
| Volume et boîte englobante de la pièce | BRep `Volume()` / `BoundingBox()` | high |
| Confinement dans le boîtier | Volume restant de `part.cut(interior)` > 1e-6 mm³ | high |
| Exclusion mutuelle des pièces | Volume d'intersection booléenne > 1e-6 mm³ | high |
| Interférence avec obstacle | Volume d'intersection booléenne > 1e-6 mm³ | high |
| Dégagement | Distance minimale entre boîtes englobantes < dégagement déclaré | medium |

Codes d'erreur : `OUT_OF_ENCLOSURE`, `COMPONENT_OVERLAP`, `ENCLOSURE_OVERLAP`, `CLEARANCE_VIOLATION`, `STEP_IMPORT_FAILED`, `GEOMETRY_CHECK_FAILED`, `CADQUERY_MISSING`, `INVALID_GEOMETRY`. `details.confidence` est explicitement marqué `high`, tandis que le dégagement AABB est décrit séparément comme medium, conformément à la discipline de « résultats de simulation par niveaux ».

Vérification réelle dans DSH (CadQuery 2.8.0 / OCP 7.9.3.1) : le STEP de carte KiCad exporté par Thor (volume 612 mm³) et une pièce autonome passent normalement ; deux pièces qui se chevauchent signalent `COMPONENT_OVERLAP` (300 mm³), une pièce hors limites signale `OUT_OF_ENCLOSURE` (488 mm³ hors du boîtier).

## Contraintes souples FEA et thermiques

`magni_tolerance_check` (`worst-case`) :

- Pire cas d'une chaîne de dimensions linéaires : `Σ(nominal±tol)`, avec l'intervalle de référence RSS (`√Σtol²`, calculé séparément pour les tolérances positives et négatives) ;
- L'intervalle `requirement{min?,max?}` est le critère d'acceptation ; un dépassement dans le pire cas fait échouer la vérification (`TOLERANCE_STACK_EXCEEDS_REQUIREMENT`) ; le RSS n'est qu'une référence et ne relâche pas l'acceptation ;
- Renvoie `worstCase`, `rss`, `margin` et la part de tolérance de chaque dimension, avec `confidence="high"` (calcul fermé) ;
- Heimdall l'appelle à l'étape `mechanical` selon le champ `mechanicalTolerance` du contrat ; lorsque ce champ est fourni, un échec bloque l'étape et génère un point de risque `Critical`.

`magni_fea_check` (`linear-static-beam`) :

- Éléments de poutre Euler-Bernoulli à 2 DOF/nœud, charges nodales cohérentes, élimination de Gauss en Python pur ;
- Prend en charge `cantilever` (charge ponctuelle/charge répartie en extrémité) et `simply-supported` (charge ponctuelle/charge répartie à mi-portée) ;
- Renvoie `maxDeflectionMm`, `maxBendingStressMPa`, `safetyFactor`, comparés à `safetyFactorRequired` et à `deflectionLimitMm` facultatif ;
- Matériau par défaut Al6061-T6 (E=69 GPa, limite d'élasticité 276 MPa), remplaçable ;
- **Contrainte souple** : `details.constraint="soft"`, `details.confidence="medium"` ; les codes d'échec `STRESS_LIMIT_EXCEEDED` / `DEFLECTION_LIMIT_EXCEEDED` servent de référence en aval et ne constituent pas une porte de validation stricte à eux seuls.

`magni_thermal_check` (`1d-thermal-resistance`) :

- Résistance thermique série `R = t / (k·A)`, `ΔT = Q·ΣR` ;
- Prend en charge plusieurs couches (TIM, boîtier, dissipateur) et une limite `maxTemperatureC` ;
- **Contrainte souple à faible confiance** : `confidence="low"`, en ignorant la résistance de diffusion et la résistance de contact ; code d'échec `THERMAL_LIMIT_EXCEEDED`.

Les deux ne dépendent pas de CadQuery ; le `python3` du système suffit. Vérification réelle dans DSH : poutre en console en aluminium 80×20×2 mm avec 10 N en extrémité → flèche 1,855 mm, contrainte 60 MPa, coefficient de sécurité 4,6 ; exemple de résistance thermique (0,5 mm / 3 W·m⁻¹·K⁻¹, 900 mm², 20 W) → 28,7 °C.

## Export de plan mécanique (`magni_export_drawing`)

`export_drawing.py` utilise l'exporteur SVG HLR de CadQuery pour projeter le solide STEP (ou l'assemblage `parts`) en plan avec lignes cachées : `view` accepte `iso` / `front` / `top` / `side`, par défaut `iso` ; `strokeWidth=-1` laisse CadQuery choisir automatiquement l'épaisseur de trait selon l'échelle de la vue, évitant les bandes noires épaisses aux forts agrandissements. Renvoie `details.svgPath` / `bytes` / `format` / `view` / `bounds` / `partCount` / `cadquery_version`, avec une limite SVG de 16 Mo. Codes d'erreur : `CADQUERY_MISSING`, `DRAWING_SOURCE_MISSING` (STEP inexistant ou non importable), `DRAWING_EXPORT_FAILED`, `INVALID_DRAWING`.

## Contrat de service

Le plugin expose les capacités de l'exécuteur via `ctx.provide('hermodMechanical', new MagniService(runner, onResult))` :

```ts
interface MagniService {
  checkEnvironment(signal): Promise<MagniResult>
  geometryCheck({ parts, enclosure? }, signal): Promise<MagniResult>
  interferenceCheck({ components, enclosure }, signal): Promise<MagniResult>
  feaCheck(input, signal): Promise<MagniResult>
  thermalCheck(input, signal): Promise<MagniResult>
  exportMesh({ stepPath?, parts?, tolerance?, maxTriangles? }, signal): Promise<MagniResult>
  exportDrawing({ stepPath?, parts?, view?, outputPath? }, signal): Promise<MagniResult>
  generateEnclosure({ envelope, boardStepPath, outputPath?, ... }, signal): Promise<MagniResult>
}
```

L'étape `mechanical` de Heimdall construit `parts: [{ id: 'assembly', stepPath }]` à partir de `stepPath` et transmet l'`enclosure` du contrat ; un échec requis bloque l'avancement de l'étape. Les outils et la porte de validation partagent le même service, donc le reflux d'événements est cohérent.

## Contrat de preuve unifié

```json
{
  "schema_version": "magni.evidence.v1",
  "passed": false,
  "tool": "magni_interference_check",
  "library_version": "hermod-magni-interference@0.1.0",
  "evidence": [{ "kind": "verdict", "detail": "1 violation(s)." }],
  "errors": [{ "code": "OUT_OF_ENCLOSURE", "message": "J1 is not fully inside the enclosure interior.", "refDes": "J1" }],
  "details": { "component_count": 1, "violations": [] }
}
```

Le `parseMagniResult` côté Node valide le contrat ; une sortie non conforme échoue directement.

## Reflux d'événements

Après chaque exécution d'outil, publie `hermod/executor-result` ; Kvasir écoute les échecs et écrit des traces de niveau B.

## Gestion des processus enfants

Mêmes contraintes `PythonRunner` que Thor : nettoyage au déchargement via `ctx.effect`, annulation via `exec.signal`, kill forcé au délai, limite de sortie, `python` (Windows)/`python3` (macOS/Linux) avec `-I`, validation du nom/chemin de script. Ce runner est actuellement maintenu séparément dans Thor et Magni ; il pourra être extrait dans un paquet partagé ultérieurement.

## Configuration

| Champ | Valeur par défaut | Description |
|---|---|---|
| `pythonPath` | Windows `python` ; macOS/Linux `python3` | Interpréteur Python ; `HERMOD_PYTHON` peut remplacer la valeur par défaut. CadQuery est recommandé dans le venv du dépôt : POSIX `.venv/bin/python`, Windows `.venv\Scripts\python.exe` (déjà dans gitignore) |
| `scriptsDir` | `scripts/` du paquet | Répertoire des scripts Python |
| `timeoutMs` | `30000` | Délai maximal strict par script |
| `maxOutputBytes` | `1048576` | Limite de capture de stdout |

## Développement

```sh
cd dsh-hermod-magni
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

Couverture des tests : enregistrement des outils, détection de l'environnement (détection automatique des venv POSIX/Windows), AABB à l'intérieur réussi/hors limites/interférence avec obstacle/chevauchement de composants/dégagement insuffisant/géométrie invalide, rejet d'une requête STEP vide, géométrie CadQuery réelle et maillage STEP mono/multi-pièces (si `.venv` existe ou si `MAGNI_TEST_PYTHON` est défini), FEA réussi/dépassement (flèche et contrainte), résistance thermique réussie/surchauffe, empilement de tolérances réussi/hors tolérance/entrée invalide, génération de boîtier + contenance STEP + enveloppe trop petite, publication d'événements. La suite passe 18/18 sur macOS avec CadQuery 2.8 ; les 16 tests précédents passaient sur Linux (Ubuntu 24.04 + CadQuery 2.8 / OCP 7.9.3.1).

Lancer localement les tests CAD réels avec le venv du dépôt :

```sh
cd dsh-hermod-magni
python3 -m venv .venv
.venv/bin/python -m pip install cadquery
MAGNI_TEST_PYTHON="$PWD/.venv/bin/python" pnpm test
```

## Suite

- Mapper automatiquement la géométrie du boîtier/des points de fixation vers des éléments poutre ou coque, pour réduire les paramètres manuels ;
- Prendre en charge la lecture directe de l'assemblage de carte depuis le STEP KiCad et effectuer des vérifications inter-domaines (électronique ↔ mécanique) ;
- Lors de l'introduction d'un solveur externe (CalculiX, etc.), conserver l'annotation de faible confiance et la sémantique de contrainte souple actuelles.
