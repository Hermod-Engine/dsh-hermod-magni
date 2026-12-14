<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-magni

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> Pre-release: Hermod 0.1.0 is published on npm (`dsh-hermod@0.1.0` plus seven plugin packages); the beta can still install from local tarballs.

Hermod mechanical executor. Node.js handles the DSH plugin lifecycle, parameter validation and child process I/O; all geometry computation happens in `scripts/*.py`.

## Architecture

[![Magni mechanical evidence pipeline](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.en.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.en.svg)

*BRep geometry, meshing and drawings, plus tolerance/FEA/thermal physics with explicit confidence levels.*

## Current status (M25-F: enclosure generation)

| Tool | Purpose | Dependencies |
|---|---|---|
| `magni_check_environment` | Detect CadQuery / OCP / FreeCAD / `freecadcmd` | None |
| `magni_interference_check` | AABB containment, obstacle interference, component overlap, clearance check | Python standard library only |
| `magni_geometry_check` | Import STEP, BRep volumetric containment/interference check and AABB clearance check | CadQuery / OCP |
| `magni_generate_enclosure` | Build a deterministic open-top enclosure shell around a board STEP inside the requirement envelope, with walls, floor and four board supports | CadQuery / OCP |
| `magni_export_mesh` | Tessellate a single STEP or `parts` assembly into a render mesh (vertices/indices/per-part offsets/bounding boxes), automatically reducing precision to meet the output limit | CadQuery / OCP |
| `magni_fea_check` | Linear static Euler-Bernoulli beam FEM: deflection, bending stress, safety factor (soft constraint, medium) | Python standard library only |
| `magni_tolerance_check` | Deterministic tolerance stack-up: worst-case interval + RSS reference, requirement interval and margins | Python standard library only |
| `magni_thermal_check` | One-dimensional steady-state thermal resistance network: temperature rise and temperature limit (soft constraint, low) | Python standard library only |

`magni_geometry_check` returns, in `details.interferenceRegions`, the exact BRep intersection bounding box of each overlapping pair (`{kind,a,b,volume,min,max}`), for the canvas to locate interference regions.

CadQuery 2.8 is installed on this machine (Python 3.14 venv), and `magni_check_environment` reports the real version; when not installed, `magni_geometry_check` returns structured `CADQUERY_MISSING`. `magni_interference_check` is always available as a conservative fallback when no CAD kernel is present.

## Enclosure generation (M25-F)

`magni_generate_enclosure` (`scripts/generate_enclosure.py`) imports the real board STEP, reads its BRep bounding box, and builds a rectangular open-top shell around it:

- outer width/depth = board width/depth + 2 × `clearanceMm` + 2 × `wallThicknessMm`;
- outer height = `supportHeightMm` + `floorThicknessMm` + board height + `clearanceMm`;
- the cavity is cut through the top face, so the result is an open-top base, not a closed box;
- four cylindrical supports (default 4 mm diameter, 3 mm high, inset 4 mm) raise the board above the floor;
- optional `connectors[]` (`{id, kind?, edge, positionMm, widthMm, heightMm}`) cut rectangular side-wall openings from the board top up to connector height + `openingMarginMm` (through the open top when taller) and report their aperture boxes.

Defaults: `wallThicknessMm=2`, `clearanceMm=4`, `floorThicknessMm=2`, `supportDiameterMm=4`, `supportHeightMm=3`, `supportInsetMm=4`, `openingMarginMm=1`. All values are range-checked. The shell must fit inside the `envelope{min,max}` corners; otherwise the tool returns `ENCLOSURE_ENVELOPE_TOO_SMALL` with the required width/depth/height and writes no file. Opening errors: `ENCLOSURE_OPENING_OVERLAP` (openings intersect), `ENCLOSURE_CONNECTOR_OUTSIDE_BOARD` (connector body exceeds the board outline), `ENCLOSURE_OPENING_OUT_OF_BOUNDS` (opening exceeds the wall); other codes: `ENCLOSURE_SOURCE_MISSING`, `ENCLOSURE_EXPORT_FAILED`, `INVALID_ENCLOSURE_INPUT`, `CADQUERY_MISSING`. Omitting connectors leaves the shell unchanged.

On success `details` carries `enclosurePath` (absolute), `bytes`, `outer`, `interior`, `interiorSizeMm`, `outerSizeMm`, `boardBounds`, `fitsEnvelope`, `wallThicknessMm`, `clearanceMm`, `floorThicknessMm`, `supports[]`, `supportCount`, `connectors`, `openings[]`, `openingCount`, `volumeMm3` and `cadqueryVersion`. Heimdall writes `interior` into `contract.enclosure`, so the existing `magni_geometry_check` containment check consumes the generated cavity directly.

```sh
echo '{"envelope":{"min":[-60,-40,-15],"max":[60,40,15]},"boardStepPath":"board.step","outputPath":"enclosure.step"}' \
  | python -I scripts/generate_enclosure.py
```

## Interference check rules (`aabb-keepout-v1`)

Input:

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

Output error codes:

| Error code | Meaning |
|---|---|
| `OUT_OF_ENCLOSURE` | A component is not fully inside the enclosure cavity |
| `ENCLOSURE_OVERLAP` | A component overlaps an obstacle such as a rib/boss |
| `COMPONENT_OVERLAP` | Two components overlap |
| `CLEARANCE_VIOLATION` | Insufficient clearance between a component and an obstacle/another component |
| `INVALID_GEOMETRY` | min/max is not a valid `[x,y,z]`, or min > max |

Coordinates are in millimeters; touching faces do not count as overlap (epsilon-based). The result includes `details.violations`, making it easy for Heimdall to present and Kvasir to trace.

## STEP geometry check (`brep-step-v1`)

Input:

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

Rules:

| Check | Method | Confidence |
|---|---|---|
| Part volume and bounding box | BRep `Volume()` / `BoundingBox()` | high |
| Enclosure containment | Remaining volume of `part.cut(interior)` > 1e-6 mm³ | high |
| Component mutual exclusion | Boolean intersection volume > 1e-6 mm³ | high |
| Obstacle interference | Boolean intersection volume > 1e-6 mm³ | high |
| Clearance | Shortest bounding-box distance < declared clearance | medium |

Error codes: `OUT_OF_ENCLOSURE`, `COMPONENT_OVERLAP`, `ENCLOSURE_OVERLAP`, `CLEARANCE_VIOLATION`, `STEP_IMPORT_FAILED`, `GEOMETRY_CHECK_FAILED`, `CADQUERY_MISSING`, `INVALID_GEOMETRY`. `details.confidence` is explicitly marked `high`, while the AABB clearance is separately described as medium, in line with the "tiered simulation results" discipline.

Real DSH verification (CadQuery 2.8.0 / OCP 7.9.3.1): Thor's exported KiCad board STEP (volume 612 mm³) and a standalone part pass normally; two overlapping parts report `COMPONENT_OVERLAP` (300 mm³), and an out-of-bounds part reports `OUT_OF_ENCLOSURE` (488 mm³ outside the enclosure).

## FEA and thermal soft constraints

`magni_tolerance_check` (`worst-case`):

- Worst case of a linear dimension chain: `Σ(nominal±tol)`, with the RSS reference interval (`√Σtol²`, computed separately for positive and negative tolerances);
- The `requirement{min?,max?}` interval is the acceptance criterion; a worst-case excursion fails the check (`TOLERANCE_STACK_EXCEEDS_REQUIREMENT`); RSS is only a reference and does not relax acceptance;
- Outputs `worstCase`, `rss`, `margin` and each dimension's tolerance share, with `confidence="high"` (closed-form computation);
- Heimdall calls it during the `mechanical` stage according to the contract's `mechanicalTolerance`; when that field is provided, failure blocks the stage and generates a `Critical` hotspot.

`magni_fea_check` (`linear-static-beam`):

- Euler-Bernoulli beam elements with 2 DOF/node, consistent nodal loads, pure-Python Gaussian elimination;
- Supports `cantilever` (tip point load/uniform load) and `simply-supported` (midspan point load/uniform load);
- Outputs `maxDeflectionMm`, `maxBendingStressMPa`, `safetyFactor`, compared against `safetyFactorRequired` and optional `deflectionLimitMm`;
- Default material Al6061-T6 (E=69 GPa, yield 276 MPa), overridable;
- **Soft constraint**: `details.constraint="soft"`, `details.confidence="medium"`; failure codes `STRESS_LIMIT_EXCEEDED` / `DEFLECTION_LIMIT_EXCEEDED` are for downstream reference and do not constitute a hard gate on their own.

`magni_thermal_check` (`1d-thermal-resistance`):

- Series thermal resistance `R = t / (k·A)`, `ΔT = Q·ΣR`;
- Supports multiple layers (TIM, enclosure, heatsink) and a `maxTemperatureC` limit;
- **Low-confidence soft constraint**: `confidence="low"`, ignoring spreading resistance and contact resistance; failure code `THERMAL_LIMIT_EXCEEDED`.

Neither depends on CadQuery; the system `python3` is sufficient. Real DSH verification: an 80×20×2 mm aluminum cantilever with 10 N at the tip → deflection 1.855 mm, stress 60 MPa, safety factor 4.6; thermal resistance sample (0.5 mm / 3 W·m⁻¹·K⁻¹, 900 mm², 20 W) → 28.7 °C.

## Mechanical drawing export (`magni_export_drawing`)

`export_drawing.py` uses CadQuery's HLR SVG exporter to project the STEP solid (or `parts` assembly) into a hidden-line drawing: `view` supports `iso` / `front` / `top` / `side`, defaulting to `iso`; `strokeWidth=-1` lets CadQuery choose the stroke width automatically according to the view scale, avoiding thick black bars at large zoom factors. It returns `details.svgPath` / `bytes` / `format` / `view` / `bounds` / `partCount` / `cadquery_version`, with an SVG limit of 16 MB. Error codes: `CADQUERY_MISSING`, `DRAWING_SOURCE_MISSING` (STEP does not exist or cannot be imported), `DRAWING_EXPORT_FAILED`, `INVALID_DRAWING`.

## Service contract

The plugin exposes executor capabilities via `ctx.provide('hermodMechanical', new MagniService(runner, onResult))`:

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

Heimdall's `mechanical` stage builds `parts: [{ id: 'assembly', stepPath }]` from `stepPath` and passes in the contract's `enclosure`; a required failure blocks stage advancement. Tools and the gate share the same service, so event reflux is consistent.

## Unified evidence contract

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

The Node side's `parseMagniResult` validates the contract; non-compliant output fails directly.

## Event reflux

After every tool execution it publishes `hermod/executor-result`; Kvasir listens for failures and writes tier-B traces.

## Child process management

The same `PythonRunner` constraints as Thor: `ctx.effect` cleanup on unload, `exec.signal` cancellation, forced kill on timeout, output limit, `python` (Windows)/`python3` (macOS/Linux) with `-I`, script name/path validation. This runner is currently maintained separately in Thor and Magni; it can be extracted into a shared package later.

## Configuration

| Field | Default | Description |
|---|---|---|
| `pythonPath` | Windows `python`; macOS/Linux `python3` | Python interpreter; `HERMOD_PYTHON` can override the default. CadQuery is recommended in the repository venv: POSIX `.venv/bin/python`, Windows `.venv\Scripts\python.exe` (already gitignored) |
| `scriptsDir` | Package `scripts/` | Python script directory |
| `timeoutMs` | `30000` | Hard timeout per script |
| `maxOutputBytes` | `1048576` | stdout capture limit |

## Development

```sh
cd dsh-hermod-magni
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

Test coverage: tool registration, environment detection (automatic POSIX/Windows venv detection), AABB inside pass/out-of-bounds/obstacle interference/component overlap/insufficient clearance/invalid geometry, empty STEP request rejection, real CadQuery geometry and single/multi-part STEP mesh tessellation (when `.venv` exists or `MAGNI_TEST_PYTHON` is set), FEA pass/limit exceeded (deflection and stress), thermal resistance pass/over-temperature, tolerance stack-up pass/out-of-tolerance/invalid input, enclosure shell generation + STEP containment + too-small envelope, event publication. The suite is 18/18 on macOS with CadQuery 2.8, and the previous 16 tests passed on Linux (Ubuntu 24.04 + CadQuery 2.8 / OCP 7.9.3.1).

Run real CAD tests locally with the repository venv:

```sh
cd dsh-hermod-magni
python3 -m venv .venv
.venv/bin/python -m pip install cadquery
MAGNI_TEST_PYTHON="$PWD/.venv/bin/python" pnpm test
```

## Next steps

- Automatically map enclosure/mounting-point geometry to beam or shell elements, reducing manual parameters;
- Support reading the board-level assembly directly from KiCad STEP and performing cross-domain (electrical ↔ mechanical) checks;
- When introducing an external solver (CalculiX etc.), keep the current low-confidence annotation and soft-constraint semantics.
