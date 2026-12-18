<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-magni — Hermod mechanical executor

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> Pre-release: `dsh-hermod@0.1.0` is published on npm as part of the Hermod bundle.

Magni turns the electrical board into mechanical reality: an enclosure that fits around the real STEP model, openings for connectors, B-rep containment and interference checks, 3D meshes for the canvas, tolerance stack-up, advisory FEA and thermal checks, and mechanical drawings.

## What it does for you

- **Generates a real enclosure.** Reads the board STEP bounding box, builds an open-top enclosure with configurable wall, floor, clearance and standoffs, and cuts rectangular side-wall openings for connectors and optional side-wall ventilation slot arrays, and can add a flat lid plate — failing with the required dimensions if the enclosure does not fit your envelope.
- **Checks that the board actually fits.** B-rep geometry checks verify containment inside the enclosure cavity, mutual exclusion between parts and obstacles, with exact interference regions. AABB clearance checks are clearly labeled medium confidence.
- **Lets you see and locate problems.** Exports tessellated meshes (multi-part assemblies supported) with automatic level-of-detail reduction within an output budget, plus per-part offsets and exact interference boxes for highlighting in the 3D and PCB top views.
- **Checks tolerances and physics soft constraints.** `magni_tolerance_check` computes worst-case linear stack-up against a requirement with RSS as reference (high confidence, no CAD needed). `magni_fea_check` (linear-static beam FEM, medium confidence) and `magni_thermal_check` (one-dimensional thermal resistance, low confidence) are advisory soft constraints and always return their confidence.
- **Produces drawings** as SVG projections (`iso`, `front`, `top`, `side`) via CadQuery HLR, and reports environment diagnostics.

## Architecture at a glance

[![Magni mechanical pipeline](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.en.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.en.svg)

*From STEP input to enclosure generation, B-rep checks, meshes, tolerance/FEA/thermal evidence and drawings through CadQuery and OCP.*

## Use it from the canvas

In the Hermod canvas:

- The product design tab builds the enclosure around the generated board and reports the cavity, supports, connector openings, ventilation slots and the optional lid.
- The mechanical checkpoint runs the real B-rep containment check against the contract's enclosure interior and STEP.
- Evidence "Locate" highlights interference boxes and opens the 3D / PCB top view of the real mesh.
- Optional tolerance, FEA and thermal data in the contract produce advisory evidence without acting as standalone hard gates.

## Tools

| Tool | What it returns |
| --- | --- |
| `magni_check_environment` | CadQuery/OCP availability and versions |
| `magni_generate_enclosure` | Enclosure STEP, interior/outer bounds, supports, openings, volume and byte size, ventilation slots |
| `magni_geometry_check` | B-rep containment / exclusion / obstacle results and interference regions |
| `magni_interference_check` | Pairwise AABB clearance and interference (medium confidence) |
| `magni_export_mesh` | Tessellated triangle mesh with per-part offsets and bounds |
| `magni_export_drawing` | SVG mechanical drawing (`iso`, `front`, `top`, `side`) |
| `magni_tolerance_check` | Worst-case linear stack-up, RSS reference, per-dimension margins |
| `magni_fea_check` | Linear-static beam FEM soft check (medium confidence) |
| `magni_thermal_check` | One-dimensional thermal-resistance soft check (low confidence) |

## Configuration

| Field | Default | Description |
| --- | --- | --- |
| `pythonPath` | Windows `python`; macOS/Linux `python3` | Python interpreter; `HERMOD_PYTHON` overrides the default. CadQuery is recommended in the repository venv (POSIX `.venv/bin/python`, Windows `.venv\Scripts\python.exe`) |
| `scriptsDir` | Package `scripts/` | Python script directory |
| `timeoutMs` | `30000` | Hard timeout per script |
| `maxOutputBytes` | `1048576` | stdout capture limit |

## Limits

- Requires CadQuery 2.8; without it, checks return `CADQUERY_MISSING` instead of a fabricated pass.
- FEA and thermal checks are simplified advisory models with explicit confidence levels; they do not replace full multiphysics simulation.
- Connector envelopes are nominal; generate the board and enclosure together for consistent openings.
- Generated enclosures are rectangular open-top shells, not fully styled or manufacturable consumer housings.

## Development

```sh
cd dsh-hermod-magni
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

See [Status and limits](https://github.com/Hermod-Engine/.github/blob/main/docs/status.md) and the [documentation portal](https://hermod-engine.github.io/.github/).
