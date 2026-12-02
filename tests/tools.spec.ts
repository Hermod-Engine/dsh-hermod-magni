import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import type { Context } from '@deepseek-ai/cordis'
import type { ToolDefinition, ToolRunContext } from '@deepseek-ai/dsh-tools'
import { apply } from '../src/index.js'
import type { Config } from '../src/config.js'
import type { MagniResult } from '../src/evidence.js'

const SCRIPTS_DIR = fileURLToPath(new URL('../scripts', import.meta.url))

function makeConfig(overrides: Partial<Config> = {}): Config {
  return {
    pythonPath: 'python3',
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
  it('registers both mechanical tools', () => {
    const { tools } = setup()
    expect(tools.map((tool) => tool.name).sort()).toEqual([
      'magni_check_environment',
      'magni_interference_check',
    ])
  })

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
