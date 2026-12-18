import {
  defineTool,
  type ToolDefinition,
  type ValueSchemaSpec,
} from '@deepseek-ai/dsh-tools'
import type { MagniResult } from './evidence.js'
import type { MagniService } from './service.js'

export interface MagniToolDeps {
  service: MagniService
}

const MAGNI_RESULT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    passed: { type: 'boolean', required: true },
    tool: { type: 'string', required: true },
    library_version: { type: 'string', required: true },
    evidence: {
      type: 'array',
      required: true,
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          kind: { type: 'string', required: true },
          detail: { type: 'string', required: true },
        },
      },
    },
    errors: {
      type: 'array',
      required: true,
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          code: { type: 'string', required: true },
          message: { type: 'string', required: true },
          refDes: { type: 'string' },
        },
      },
    },
    details: { type: 'object', required: true, additionalProperties: true },
  },
} as const satisfies ValueSchemaSpec

function renderMagniResult(_args: unknown, value: MagniResult): { type: 'text'; text: string }[] {
  const codes = value.errors.map((error) => error.code).join(', ')
  if (value.passed) {
    return [
      {
        type: 'text',
        text: `PASS ${value.tool}: ${value.evidence.length} evidence item(s); library_version=${value.library_version}.`,
      },
    ]
  }
  return [
    {
      type: 'text',
      text: `FAIL ${value.tool}: ${value.errors.length} error(s)${codes ? ` [${codes}]` : ''}; library_version=${value.library_version}.`,
    },
  ]
}

export function createCheckEnvironmentTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_check_environment',
    description:
      'Probe the local mechanical toolchain (CadQuery, OCP, FreeCAD) and return structured evidence. Missing CAD tooling is a structured CADQUERY_MISSING result, never a crash.',
    parameters: {},
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(_args, exec) {
      return await deps.service.checkEnvironment(exec.signal)
    },
  })
}

const BOX_PARAM = {
  type: 'object',
  additionalProperties: false,
  description: 'Axis-aligned box in millimetres.',
  properties: {
    min: { type: 'array', items: { type: 'number' } },
    max: { type: 'array', items: { type: 'number' } },
  },
} as const

export function createGeometryCheckTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_geometry_check',
    description:
      'Load STEP parts through CadQuery/OCP and run exact BRep checks: enclosure containment, pairwise interference, obstacle interference, and AABB clearance. Returns CADQUERY_MISSING as structured evidence when the CAD kernel is unavailable.',
    parameters: {
      parts: {
        type: 'array',
        required: true,
        description:
          'STEP parts: {id, stepPath, clearance?}. Clearance is measured from the part bounding box.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            id: { type: 'string', required: true },
            stepPath: { type: 'string', required: true },
            clearance: { type: 'number' },
          },
        },
      },
      enclosure: {
        type: 'object',
        additionalProperties: false,
        description: 'Optional enclosure interior and obstacles in millimetres.',
        properties: {
          interior: BOX_PARAM,
          obstacles: {
            type: 'array',
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                id: { type: 'string' },
                min: { type: 'array', items: { type: 'number' } },
                max: { type: 'array', items: { type: 'number' } },
              },
            },
          },
        },
      },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.geometryCheck(
        {
          parts: args.parts,
          ...(args.enclosure === undefined ? {} : { enclosure: args.enclosure }),
        },
        exec.signal,
      )
    },
  })
}

export function createExportMeshTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_export_mesh',
    description:
      'Tessellate one STEP shape or a multi-part assembly through CadQuery/OCP and return a bounded render mesh (vertices, triangle indices, per-part offsets, bounds) in details for real-geometry previews.',
    parameters: {
      stepPath: {
        type: 'string',
        description: 'Absolute path to one STEP file; omit when passing parts.',
      },
      parts: {
        type: 'array',
        description: 'Assembly parts: {id, stepPath}. Merged into one mesh with per-part offsets.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            id: { type: 'string', required: true },
            stepPath: { type: 'string', required: true },
          },
        },
      },
      tolerance: {
        type: 'number',
        description: 'Initial linear deflection in millimetres; default 0.2.',
      },
      maxTriangles: {
        type: 'integer',
        description: 'Upper bound on output triangles; default 30000.',
      },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.exportMesh(
        {
          ...(args.stepPath === undefined ? {} : { stepPath: args.stepPath }),
          ...(args.parts === undefined ? {} : { parts: args.parts }),
          ...(args.tolerance === undefined ? {} : { tolerance: args.tolerance }),
          ...(args.maxTriangles === undefined ? {} : { maxTriangles: args.maxTriangles }),
        },
        exec.signal,
      )
    },
  })
}

export function createExportDrawingTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_export_drawing',
    description:
      'Project one STEP shape or a multi-part assembly to a hidden-line SVG mechanical drawing through CadQuery/OCP. Returns the SVG path and bounds in details; DRAWING_SOURCE_MISSING / CADQUERY_MISSING are structured results, never crashes.',
    parameters: {
      stepPath: {
        type: 'string',
        description: 'Absolute path to one STEP file; omit when passing parts.',
      },
      parts: {
        type: 'array',
        description: 'Assembly parts: {id, stepPath}. Projected as one compound.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            id: { type: 'string', required: true },
            stepPath: { type: 'string', required: true },
          },
        },
      },
      view: {
        type: 'string',
        enum: ['iso', 'front', 'top', 'side'],
        description: 'Projection direction; default iso.',
      },
      outputPath: {
        type: 'string',
        description: 'Absolute SVG output path; defaults to <first step>-drawing.svg.',
      },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.exportDrawing(
        {
          ...(args.stepPath === undefined ? {} : { stepPath: args.stepPath }),
          ...(args.parts === undefined ? {} : { parts: args.parts }),
          ...(args.view === undefined ? {} : { view: args.view }),
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createGenerateEnclosureTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_generate_enclosure',
    description:
      'Generate a deterministic open-top enclosure shell around a real board STEP through CadQuery/OCP. The shell adds 2 mm walls, a 2 mm floor and four board supports around the board bounding box, cuts side-wall openings for the supplied connectors and optional ventilation slots, cuts side-wall openings and optional ventilation slots, optionally adds a flat lid plate, then verifies it fits the mechanical envelope. Returns the STEP path, outer/interior boxes, support positions, opening boxes, vent boxes and lid details; ENCLOSURE_ENVELOPE_TOO_SMALL / ENCLOSURE_OPENING_OVERLAP / ENCLOSURE_CONNECTOR_OUTSIDE_BOARD / ENCLOSURE_VENT_OVERLAP / ENCLOSURE_VENT_OUT_OF_BOUNDS / ENCLOSURE_LID_EXPORT_FAILED / CADQUERY_MISSING are structured results.',
    parameters: {
      envelope: {
        type: 'object',
        required: true,
        description: 'Requirement envelope in millimetres: {min:[x,y,z], max:[x,y,z]}.',
        additionalProperties: false,
        properties: {
          min: {
            type: 'array',
            required: true,
            description: 'Minimum corner [x, y, z] in millimetres.',
            items: { type: 'number' },
          },
          max: {
            type: 'array',
            required: true,
            description: 'Maximum corner [x, y, z] in millimetres.',
            items: { type: 'number' },
          },
        },
      },
      boardStepPath: {
        type: 'string',
        description: 'Absolute path to the board STEP exported by Thor.',
        required: true,
      },
      outputPath: {
        type: 'string',
        description: 'Absolute STEP output path; defaults to <board>-enclosure.step.',
      },
      wallThicknessMm: {
        type: 'number',
        description: 'Wall thickness in millimetres; default 2.0.',
      },
      clearanceMm: {
        type: 'number',
        description: 'Board-to-wall and board-to-top clearance in millimetres; default 4.0.',
      },
      floorThicknessMm: {
        type: 'number',
        description: 'Floor thickness in millimetres; default 2.0.',
      },
      supportDiameterMm: {
        type: 'number',
        description: 'Support post diameter in millimetres; default 4.0.',
      },
      supportHeightMm: {
        type: 'number',
        description: 'Board height above the floor in millimetres; default 3.0.',
      },
      supportInsetMm: {
        type: 'number',
        description: 'Support inset from the board corners in millimetres; default 4.0.',
      },
      connectors: {
        type: 'array',
        description:
          'Connectors that need side-wall openings: {id, kind?, edge, positionMm, widthMm, heightMm}. edge is left=-X, right=+X, front=-Y or back=+Y; positionMm is the center along that edge in board/STEP coordinates.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            id: { type: 'string', required: true },
            kind: { type: 'string' },
            edge: {
              type: 'string',
              required: true,
              enum: ['left', 'right', 'front', 'back'],
            },
            positionMm: { type: 'number', required: true },
            widthMm: { type: 'number', required: true },
            heightMm: { type: 'number', required: true },
          },
        },
      },
      openingMarginMm: {
        type: 'number',
        description: 'Extra clearance around each connector opening in millimetres; default 1.0.',
      },
      ventilation: {
        type: 'object',
        description:
          'Optional side-wall ventilation slots: {edges?, perEdge?, slotWidthMm?, slotHeightMm?}. Edges default to left,right,back; 5 slots per edge, 2 x 8 mm.',
        additionalProperties: false,
        properties: {
          edges: {
            type: 'array',
            description: 'Side walls with slots: left, right, front, back.',
            items: { type: 'string', enum: ['left', 'right', 'front', 'back'] },
          },
          perEdge: {
            type: 'integer',
            description: 'Slots per selected wall; 1-20, default 5.',
          },
          slotWidthMm: { type: 'number', description: 'Slot width; default 2.0 mm.' },
          slotHeightMm: { type: 'number', description: 'Slot height; default 8.0 mm.' },
        },
      },
      lid: {
        type: 'object',
        description:
          'Optional flat enclosure lid resting on the shell top: {thicknessMm?, vents?} (default 2.0 mm, vents false). The lid thickness counts toward the envelope height; vents cuts deterministic top ventilation slots.',
        additionalProperties: false,
        properties: {
          thicknessMm: { type: 'number', description: 'Lid thickness in millimetres; 0.5-10, default 2.0.' },
          vents: { type: 'boolean', description: 'Cut deterministic ventilation slots into the lid.' },
        },
      },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.generateEnclosure(
        {
          envelope: args.envelope,
          boardStepPath: args.boardStepPath,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.wallThicknessMm === undefined
            ? {}
            : { wallThicknessMm: args.wallThicknessMm }),
          ...(args.clearanceMm === undefined ? {} : { clearanceMm: args.clearanceMm }),
          ...(args.floorThicknessMm === undefined
            ? {}
            : { floorThicknessMm: args.floorThicknessMm }),
          ...(args.supportDiameterMm === undefined
            ? {}
            : { supportDiameterMm: args.supportDiameterMm }),
          ...(args.supportHeightMm === undefined
            ? {}
            : { supportHeightMm: args.supportHeightMm }),
          ...(args.supportInsetMm === undefined
            ? {}
            : { supportInsetMm: args.supportInsetMm }),
          ...(args.connectors === undefined ? {} : { connectors: args.connectors }),
          ...(args.openingMarginMm === undefined
            ? {}
            : { openingMarginMm: args.openingMarginMm }),
          ...(args.ventilation === undefined ? {} : { ventilation: args.ventilation }),
          ...(args.lid === undefined ? {} : { lid: args.lid }),
        },
        exec.signal,
      )
    },
  })
}

export function createFeaCheckTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_fea_check',
    description:
      'Run a linear-static Euler-Bernoulli beam FEM as a soft mechanical constraint. Reports max deflection, bending stress, and safety factor with medium confidence; never blocks on its own.',
    parameters: {
      lengthMm: { type: 'number', required: true },
      widthMm: { type: 'number', required: true },
      thicknessMm: { type: 'number', required: true },
      boundary: { type: 'string', enum: ['cantilever', 'simply-supported'] },
      load: {
        type: 'object',
        required: true,
        additionalProperties: false,
        properties: {
          kind: { type: 'string', enum: ['point', 'distributed'], required: true },
          newtons: { type: 'number', required: true },
        },
      },
      material: {
        type: 'object',
        additionalProperties: false,
        properties: {
          name: { type: 'string' },
          youngsModulusGPa: { type: 'number' },
          yieldStrengthMPa: { type: 'number' },
        },
      },
      elements: { type: 'integer', description: 'FEM elements in [2, 200]; default 20.' },
      safetyFactorRequired: { type: 'number', description: 'Default 2.0.' },
      deflectionLimitMm: { type: 'number' },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.feaCheck(
        {
          lengthMm: args.lengthMm,
          widthMm: args.widthMm,
          thicknessMm: args.thicknessMm,
          ...(args.boundary === undefined ? {} : { boundary: args.boundary }),
          load: args.load,
          ...(args.material === undefined ? {} : { material: args.material }),
          ...(args.elements === undefined ? {} : { elements: args.elements }),
          ...(args.safetyFactorRequired === undefined
            ? {}
            : { safetyFactorRequired: args.safetyFactorRequired }),
          ...(args.deflectionLimitMm === undefined
            ? {}
            : { deflectionLimitMm: args.deflectionLimitMm }),
        },
        exec.signal,
      )
    },
  })
}

export function createThermalCheckTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_thermal_check',
    description:
      'Estimate steady-state temperature through a layer stack using a 1D thermal resistance network. Low-confidence soft constraint for early thermal screening, not a coupled FEA.',
    parameters: {
      heatW: { type: 'number', required: true },
      areaMm2: { type: 'number', required: true },
      ambientC: { type: 'number' },
      maxTemperatureC: { type: 'number' },
      layers: {
        type: 'array',
        required: true,
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            name: { type: 'string' },
            thicknessMm: { type: 'number', required: true },
            conductivityWmK: { type: 'number', required: true },
          },
        },
      },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.thermalCheck(
        {
          heatW: args.heatW,
          areaMm2: args.areaMm2,
          ...(args.ambientC === undefined ? {} : { ambientC: args.ambientC }),
          ...(args.maxTemperatureC === undefined
            ? {}
            : { maxTemperatureC: args.maxTemperatureC }),
          layers: args.layers,
        },
        exec.signal,
      )
    },
  })
}

export function createToleranceCheckTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_tolerance_check',
    description:
      'Compute a deterministic worst-case tolerance stack-up with an advisory RSS interval. Lengths are millimetres; the requirement is the acceptance interval. Closed-form arithmetic, no CAD kernel required.',
    parameters: {
      dimensions: {
        type: 'array',
        required: true,
        description:
          'Stack dimensions: {id, label?, nominal, tolPlus?, tolMinus?} in millimetres.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            id: { type: 'string', required: true },
            label: { type: 'string' },
            nominal: { type: 'number', required: true },
            tolPlus: { type: 'number' },
            tolMinus: { type: 'number' },
          },
        },
      },
      requirement: {
        type: 'object',
        required: true,
        additionalProperties: false,
        description: 'Acceptance interval in millimetres; at least one bound is required.',
        properties: {
          min: { type: 'number' },
          max: { type: 'number' },
        },
      },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.toleranceCheck(
        { dimensions: args.dimensions, requirement: args.requirement },
        exec.signal,
      )
    },
  })
}

export function createInterferenceCheckTool(deps: MagniToolDeps): ToolDefinition {
  return defineTool({
    name: 'magni_interference_check',
    description:
      'Check axis-aligned component boxes against an enclosure interior, obstacles, and clearances. Deterministic pure-Python geometry; no CAD kernel required. Returns structured violations for Heimdall and Kvasir.',
    parameters: {
      components: {
        type: 'array',
        required: true,
        description:
          'Component boxes: {id, kind?, min:[x,y,z], max:[x,y,z], clearance?}. Coordinates are millimetres.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            id: { type: 'string', required: true },
            kind: { type: 'string' },
            min: { type: 'array', items: { type: 'number' } },
            max: { type: 'array', items: { type: 'number' } },
            clearance: { type: 'number' },
          },
        },
      },
      enclosure: {
        type: 'object',
        required: true,
        additionalProperties: false,
        description:
          'Enclosure interior box plus optional obstacles (ribs, bosses, keep-outs).',
        properties: {
          interior: {
            type: 'object',
            additionalProperties: false,
            properties: {
              min: { type: 'array', items: { type: 'number' } },
              max: { type: 'array', items: { type: 'number' } },
            },
          },
          obstacles: {
            type: 'array',
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                id: { type: 'string' },
                min: { type: 'array', items: { type: 'number' } },
                max: { type: 'array', items: { type: 'number' } },
              },
            },
          },
        },
      },
    },
    output: {
      schema: MAGNI_RESULT_SCHEMA,
      render: renderMagniResult,
    },
    async execute(args, exec) {
      return await deps.service.interferenceCheck(
        { components: args.components, enclosure: args.enclosure },
        exec.signal,
      )
    },
  })
}
