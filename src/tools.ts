import {
  defineTool,
  type ToolDefinition,
  type ToolRunContext,
  type ValueSchemaSpec,
} from '@deepseek-ai/dsh-tools'
import {
  parseMagniResult,
  runnerFailureResult,
  type MagniResult,
} from './evidence.js'
import type { PythonRunner } from './python-runner.js'

export interface MagniToolDeps {
  runner: PythonRunner
  /** Kvasir consumes `hermod/executor-result`; absent in unit tests. */
  onResult?: (result: MagniResult) => void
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

async function runScript(
  deps: MagniToolDeps,
  tool: string,
  script: string,
  input: unknown,
  exec: ToolRunContext,
): Promise<MagniResult> {
  const result = await deps.runner.run(script, input, exec.signal)
  if (!result.ok) {
    if (result.code === 'ABORTED') exec.signal.throwIfAborted()
    const failure = runnerFailureResult(
      tool,
      result.code,
      result.message,
      result.stderr.length > 0 ? result.stderr : undefined,
    )
    deps.onResult?.(failure)
    return failure
  }
  const parsed = parseMagniResult(result.value)
  deps.onResult?.(parsed)
  return parsed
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
      return runScript(deps, 'magni_check_environment', 'env_probe.py', {}, exec)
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
      return runScript(
        deps,
        'magni_geometry_check',
        'step_geometry.py',
        {
          parts: args.parts,
          ...(args.enclosure === undefined ? {} : { enclosure: args.enclosure }),
        },
        exec,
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
      return runScript(
        deps,
        'magni_interference_check',
        'interference.py',
        { components: args.components, enclosure: args.enclosure },
        exec,
      )
    },
  })
}
