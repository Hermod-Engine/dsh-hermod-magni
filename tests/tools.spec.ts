import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import type { Context } from '@deepseek-ai/cordis'
import type { ToolDefinition, ToolRunContext } from '@deepseek-ai/dsh-tools'
import { apply } from '../src/index.js'
import type { Config } from '../src/config.js'
import type { MagniResult } from '../src/evidence.js'

const SCRIPTS_DIR = fileURLToPath(new URL('../scripts', import.meta.url))
const FIXTURES_DIR = fileURLToPath(new URL('./fixtures', import.meta.url))
const VENV_PYTHON = fileURLToPath(new URL('../.venv/bin/python', import.meta.url))
const itCad = existsSync(VENV_PYTHON) ? it : it.skip

function makeConfig(overrides: Partial<Config> = {}): Config {
  return {
    pythonPath: process.env.MAGNI_TEST_PYTHON ?? 'python3',
    scriptsDir: SCRIPTS_DIR,
    timeoutMs: 10_000,
    maxOutputBytes: 1_048_576,
    ...overrides,
  }
}

interface ExecutorEvent {
  executor: string
  tool: string
  passed: boolean
}

function setup(overrides: Partial<Config> = {}): {
  tools: ToolDefinition[]
  events: ExecutorEvent[]
} {
  const tools: ToolDefinition[] = []
  const events: ExecutorEvent[] = []
  const ctx = {
    tools: {
      register(definition: ToolDefinition) {
        tools.push(definition)
        return () => tools.splice(tools.indexOf(definition), 1)
      },
    },
    effect(setupEffect: () => () => void) {
      return setupEffect()
    },
    logger: () => ({
      error() {},
      warn() {},
      info() {},
      debug() {},
    }),
    emit(eventName: string, event: ExecutorEvent) {
      if (eventName === 'hermod/executor-result') events.push(event)
    },
  } as unknown as Context

  apply(ctx, makeConfig(overrides))
  return { tools, events }
}

function exec(): ToolRunContext {
  return { signal: new AbortController().signal } as unknown as ToolRunContext
}

async function run(
  tools: ToolDefinition[],
  name: string,
  args: Record<string, unknown>,
): Promise<MagniResult> {
  const tool = tools.find((entry) => entry.name === name)
  expect(tool).toBeDefined()
  return (await tool!.execute(args, exec())) as MagniResult
}

const ENCLOSURE = { interior: { min: [0, 0, 0], max: [100, 60, 30] } }

describe('magni tools', () => {
  it('registers all mechanical tools', () => {
    const { tools } = setup()
    expect(tools.map((tool) => tool.name).sort()).toEqual([
      'magni_check_environment',
      'magni_geometry_check',
      'magni_interference_check',
    ])
  })

  it('rejects empty STEP geometry requests before touching the CAD kernel', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_geometry_check', { parts: [] })

    expect(result.tool).toBe('magni_geometry_check')
    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('INVALID_GEOMETRY')
  })

  itCad('runs real BRep checks on STEP parts when CadQuery is available', async () => {
    const { tools } = setup({ pythonPath: VENV_PYTHON })
    const part = (id: string, name: string): Record<string, unknown> => ({
      id,
      stepPath: join(FIXTURES_DIR, name),
    })

    const passing = await run(tools, 'magni_geometry_check', {
      parts: [part('A', 'part-a.step'), part('C', 'part-c.step')],
      enclosure: { interior: { min: [0, 0, 0], max: [100, 100, 100] } },
    })
    expect(passing.passed).toBe(true)
    expect(passing.details.parts).toHaveLength(2)
    expect(passing.library_version).toContain('cadquery=')

    const overlap = await run(tools, 'magni_geometry_check', {
      parts: [part('A', 'part-a.step'), part('B', 'part-b.step')],
      enclosure: { interior: { min: [0, 0, 0], max: [100, 100, 100] } },
    })
    expect(overlap.passed).toBe(false)
    expect(overlap.errors.map((error) => error.code)).toContain('COMPONENT_OVERLAP')

    const outside = await run(tools, 'magni_geometry_check', {
      parts: [part('A', 'part-a.step')],
      enclosure: { interior: { min: [0, 0, 0], max: [8, 8, 8] } },
    })
    expect(outside.passed).toBe(false)
    expect(outside.errors.map((error) => error.code)).toContain('OUT_OF_ENCLOSURE')
  }, 30_000)

  it('reports the real CAD toolchain without crashing', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_check_environment', {})

    expect(result.tool).toBe('magni_check_environment')
    const capabilities = result.details.capabilities as {
      cadquery: boolean
      ocp: boolean
      freecad: boolean
      freecadcmd: boolean
    }
    expect(typeof capabilities.cadquery).toBe('boolean')
    expect(result.passed).toBe(Object.values(capabilities).some(Boolean))
  })

  it('passes a component fully inside the enclosure', async () => {
    const { tools, events } = setup()
    const result = await run(tools, 'magni_interference_check', {
      components: [{ id: 'J1', min: [10, 10, 0], max: [20, 15, 8], clearance: 1 }],
      enclosure: ENCLOSURE,
    })

    expect(result.passed).toBe(true)
    expect(result.details.component_count).toBe(1)
    expect(events[0]?.executor).toBe('magni')
    expect(events[0]?.passed).toBe(true)
  })

  it('flags a component outside the enclosure', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_interference_check', {
      components: [{ id: 'J1', min: [90, 10, 0], max: [120, 15, 8] }],
      enclosure: ENCLOSURE,
    })

    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('OUT_OF_ENCLOSURE')
  })

  it('flags overlap with an enclosure obstacle', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_interference_check', {
      components: [{ id: 'J1', min: [10, 10, 0], max: [20, 15, 8] }],
      enclosure: {
        ...ENCLOSURE,
        obstacles: [{ id: 'rib-1', min: [15, 0, 0], max: [17, 30, 30] }],
      },
    })

    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('ENCLOSURE_OVERLAP')
  })

  it('flags component overlap and clearance violations', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_interference_check', {
      components: [
        { id: 'C1', min: [10, 10, 0], max: [20, 20, 10] },
        { id: 'C2', min: [19, 10, 0], max: [29, 20, 10] },
        { id: 'C3', min: [21, 10, 0], max: [31, 20, 10], clearance: 2 },
      ],
      enclosure: ENCLOSURE,
    })

    const codes = result.errors.map((error) => error.code)
    expect(codes).toContain('COMPONENT_OVERLAP')
    expect(codes).toContain('CLEARANCE_VIOLATION')
  })

  it('reports invalid geometry as structured errors', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_interference_check', {
      components: [{ id: 'BAD', min: [0, 0], max: [1, 1, 1] }],
      enclosure: ENCLOSURE,
    })

    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('INVALID_GEOMETRY')
  })
})
