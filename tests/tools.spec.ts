import { existsSync, mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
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
const POSIX_VENV_PYTHON = fileURLToPath(new URL('../.venv/bin/python', import.meta.url))
const WINDOWS_VENV_PYTHON = fileURLToPath(
  new URL('../.venv/Scripts/python.exe', import.meta.url),
)
const VENV_PYTHON = [POSIX_VENV_PYTHON, WINDOWS_VENV_PYTHON].find((path) => existsSync(path))
const CAD_PYTHON = process.env.MAGNI_TEST_PYTHON ?? VENV_PYTHON
const itCad = CAD_PYTHON === undefined ? it.skip : it

function makeConfig(overrides: Partial<Config> = {}): Config {
  return {
    pythonPath: CAD_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3'),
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
    provide() {
      return () => {}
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
      'magni_export_drawing',
      'magni_export_mesh',
      'magni_fea_check',
      'magni_generate_enclosure',
      'magni_geometry_check',
      'magni_interference_check',
      'magni_thermal_check',
      'magni_tolerance_check',
    ])
  })

  it('stacks tolerances worst-case and reports RSS as advisory', async () => {
    const { tools } = setup()
    const pass = await run(tools, 'magni_tolerance_check', {
      dimensions: [
        { id: 'pcb', nominal: 1.6, tolPlus: 0.1, tolMinus: 0.1 },
        { id: 'spacer', nominal: 3.0, tolPlus: 0.2, tolMinus: 0.2 },
        { id: 'cover', nominal: 6.0, tolPlus: 0.1, tolMinus: 0.1 },
      ],
      requirement: { min: 10.0, max: 11.0 },
    })
    expect(pass.passed).toBe(true)
    expect(pass.details).toMatchObject({
      nominal: 10.6,
      worstCase: { min: 10.2, max: 11.0 },
      requirement: { min: 10.0, max: 11.0 },
    })
    expect(pass.details.rss).toMatchObject({ min: expect.any(Number), max: expect.any(Number) })

    const fail = await run(tools, 'magni_tolerance_check', {
      dimensions: [{ id: 'pcb', nominal: 1.6, tolPlus: 0.3, tolMinus: 0.3 }],
      requirement: { min: 1.4, max: 1.8 },
    })
    expect(fail.passed).toBe(false)
    expect(fail.errors.map((error) => error.code)).toEqual([
      'TOLERANCE_STACK_EXCEEDS_REQUIREMENT',
    ])

    const invalid = await run(tools, 'magni_tolerance_check', {
      dimensions: [],
      requirement: { min: 1 },
    })
    expect(invalid.passed).toBe(false)
    expect(invalid.errors.map((error) => error.code)).toEqual(['INVALID_TOLERANCE'])
  })

  it('rejects empty STEP geometry requests before touching the CAD kernel', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_geometry_check', { parts: [] })

    expect(result.tool).toBe('magni_geometry_check')
    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('INVALID_GEOMETRY')
  })

  it('runs the linear-static beam FEM as a soft constraint', async () => {
    const { tools } = setup()
    const passing = await run(tools, 'magni_fea_check', {
      lengthMm: 80,
      widthMm: 20,
      thicknessMm: 2,
      boundary: 'cantilever',
      load: { kind: 'point', newtons: 10 },
      safetyFactorRequired: 2,
      deflectionLimitMm: 5,
    })
    expect(passing.passed).toBe(true)
    expect(passing.details.confidence).toBe('medium')
    expect(passing.details.constraint).toBe('soft')
    expect(passing.details.maxDeflectionMm as number).toBeCloseTo(1.855, 2)
    expect(passing.details.maxBendingStressMPa as number).toBeCloseTo(60, 0)
    expect(passing.details.safetyFactor as number).toBeCloseTo(4.6, 1)

    const failing = await run(tools, 'magni_fea_check', {
      lengthMm: 80,
      widthMm: 20,
      thicknessMm: 2,
      load: { kind: 'point', newtons: 100 },
      safetyFactorRequired: 2,
      deflectionLimitMm: 5,
    })
    expect(failing.passed).toBe(false)
    expect(failing.errors.map((error) => error.code)).toContain('STRESS_LIMIT_EXCEEDED')
    expect(failing.errors.map((error) => error.code)).toContain('DEFLECTION_LIMIT_EXCEEDED')
  })

  it('runs the thermal resistance check as a low-confidence soft constraint', async () => {
    const { tools } = setup()
    const passing = await run(tools, 'magni_thermal_check', {
      heatW: 20,
      areaMm2: 900,
      ambientC: 25,
      maxTemperatureC: 85,
      layers: [{ name: 'TIM', thicknessMm: 0.5, conductivityWmK: 3 }],
    })
    expect(passing.passed).toBe(true)
    expect(passing.details.confidence).toBe('low')
    expect(passing.details.temperatureC as number).toBeCloseTo(28.7, 1)

    const failing = await run(tools, 'magni_thermal_check', {
      heatW: 20,
      areaMm2: 900,
      ambientC: 25,
      maxTemperatureC: 27,
      layers: [{ name: 'TIM', thicknessMm: 0.5, conductivityWmK: 3 }],
    })
    expect(failing.passed).toBe(false)
    expect(failing.errors.map((error) => error.code)).toContain('THERMAL_LIMIT_EXCEEDED')
  })

  itCad('runs real BRep checks on STEP parts when CadQuery is available', async () => {
    const { tools } = setup({ pythonPath: CAD_PYTHON! })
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
    const regions = overlap.details.interferenceRegions as
      | { a: string; b: string; min: number[]; max: number[] }[]
    expect(regions).toHaveLength(1)
    expect(regions[0]).toMatchObject({ a: 'A', b: 'B' })
    expect(regions[0]!.min).toHaveLength(3)

    const outside = await run(tools, 'magni_geometry_check', {
      parts: [part('A', 'part-a.step')],
      enclosure: { interior: { min: [0, 0, 0], max: [8, 8, 8] } },
    })
    expect(outside.passed).toBe(false)
    expect(outside.errors.map((error) => error.code)).toContain('OUT_OF_ENCLOSURE')
  }, 30_000)

  itCad('tessellates a STEP part into a render mesh when CadQuery is available', async () => {
    const { tools } = setup({ pythonPath: CAD_PYTHON! })
    const result = await run(tools, 'magni_export_mesh', {
      stepPath: join(FIXTURES_DIR, 'part-a.step'),
      tolerance: 0.2,
      maxTriangles: 5_000,
    })

    expect(result.passed).toBe(true)
    expect(result.tool).toBe('magni_export_mesh')
    const details = result.details as {
      triangleCount: number
      vertexCount: number
      vertices: number[]
      indices: number[]
      bounds: { min: number[]; max: number[] }
      parts: { id: string; indexOffset: number; indexCount: number }[]
    }
    expect(details.triangleCount).toBeGreaterThan(0)
    expect(details.vertices).toHaveLength(details.vertexCount * 3)
    expect(details.indices).toHaveLength(details.triangleCount * 3)
    expect(details.bounds.min).toHaveLength(3)
    expect(details.parts).toHaveLength(1)

    const assembly = await run(tools, 'magni_export_mesh', {
      parts: [
        { id: 'A', stepPath: join(FIXTURES_DIR, 'part-a.step') },
        { id: 'B', stepPath: join(FIXTURES_DIR, 'part-b.step') },
      ],
      tolerance: 0.2,
      maxTriangles: 5_000,
    })
    expect(assembly.passed).toBe(true)
    const merged = assembly.details as {
      partCount: number
      parts: { id: string; vertexOffset: number; indexOffset: number; indexCount: number }[]
      indices: number[]
    }
    expect(merged.partCount).toBe(2)
    expect(merged.parts.map((part) => part.id)).toEqual(['A', 'B'])
    expect(merged.parts[1]!.vertexOffset).toBeGreaterThan(0)
    expect(merged.parts[1]!.indexOffset).toBe(merged.parts[0]!.indexCount)
    expect(merged.indices.length).toBeGreaterThan(merged.parts[1]!.indexOffset)
  }, 30_000)

  itCad('exports a hidden-line SVG drawing from a STEP part', async () => {
    const { tools } = setup({ pythonPath: CAD_PYTHON! })
    const outDir = mkdtempSync(join(tmpdir(), 'magni-drawing-'))
    const outputPath = join(outDir, 'part-a-drawing.svg')

    const result = await run(tools, 'magni_export_drawing', {
      stepPath: join(FIXTURES_DIR, 'part-a.step'),
      view: 'top',
      outputPath,
    })

    expect(result.passed).toBe(true)
    expect(result.tool).toBe('magni_export_drawing')
    const details = result.details as {
      svgPath: string
      bytes: number
      format: string
      view: string
      partCount: number
      bounds: { min: number[]; max: number[] }
    }
    expect(details.svgPath).toBe(outputPath)
    expect(details.format).toBe('svg')
    expect(details.view).toBe('top')
    expect(details.partCount).toBe(1)
    expect(details.bytes).toBeGreaterThan(0)
    expect(details.bounds.min).toHaveLength(3)
    expect(existsSync(outputPath)).toBe(true)
    expect(readFileSync(outputPath, 'utf8')).toContain('<svg')

    const assembly = await run(tools, 'magni_export_drawing', {
      parts: [
        { id: 'A', stepPath: join(FIXTURES_DIR, 'part-a.step') },
        { id: 'B', stepPath: join(FIXTURES_DIR, 'part-b.step') },
      ],
      outputPath: join(outDir, 'assembly-drawing.svg'),
    })
    expect(assembly.passed).toBe(true)
    expect((assembly.details as { partCount: number }).partCount).toBe(2)
    expect(existsSync(join(outDir, 'assembly-drawing.svg'))).toBe(true)
  }, 30_000)

  itCad('generates an open-top enclosure shell around a STEP board', async () => {
    const { tools } = setup({ pythonPath: CAD_PYTHON! })
    const outDir = mkdtempSync(join(tmpdir(), 'magni-enclosure-'))
    const outputPath = join(outDir, 'enclosure.step')

    const result = await run(tools, 'magni_generate_enclosure', {
      envelope: { min: [-50, -50, -20], max: [50, 50, 20] },
      boardStepPath: join(FIXTURES_DIR, 'part-a.step'),
      outputPath,
    })

    expect(result.passed).toBe(true)
    expect(result.tool).toBe('magni_generate_enclosure')
    const details = result.details as {
      enclosurePath: string
      bytes: number
      outer: { min: number[]; max: number[] }
      interior: { min: number[]; max: number[] }
      supportCount: number
      fitsEnvelope: boolean
      wallThicknessMm: number
    }
    expect(details.enclosurePath).toBe(outputPath)
    expect(details.bytes).toBeGreaterThan(0)
    expect(details.fitsEnvelope).toBe(true)
    expect(details.wallThicknessMm).toBe(2)
    expect(details.supportCount).toBe(4)
    expect(details.outer.min).toHaveLength(3)
    expect(details.interior.min).toHaveLength(3)
    expect(existsSync(outputPath)).toBe(true)

    const containment = await run(tools, 'magni_geometry_check', {
      parts: [{ id: 'board', stepPath: join(FIXTURES_DIR, 'part-a.step') }],
      enclosure: { interior: details.interior },
    })
    expect(containment.passed).toBe(true)

    const tooSmallPath = join(outDir, 'too-small.step')
    const tooSmall = await run(tools, 'magni_generate_enclosure', {
      envelope: { min: [-5, -5, -5], max: [5, 5, 5] },
      boardStepPath: join(FIXTURES_DIR, 'part-a.step'),
      outputPath: tooSmallPath,
    })
    expect(tooSmall.passed).toBe(false)
    expect(tooSmall.errors.map((error) => error.code)).toContain(
      'ENCLOSURE_ENVELOPE_TOO_SMALL',
    )
    expect(existsSync(tooSmallPath)).toBe(false)
  }, 30_000)

  itCad('cuts validated connector openings into enclosure walls', async () => {
    const { tools } = setup({ pythonPath: CAD_PYTHON! })
    const outDir = mkdtempSync(join(tmpdir(), 'magni-openings-'))
    const boardStepPath = join(FIXTURES_DIR, 'part-a.step')
    const envelope = { min: [-50, -50, -20], max: [50, 50, 20] }

    const plain = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'plain.step'),
    })
    expect(plain.passed).toBe(true)
    const plainVolume = (plain.details as { volumeMm3: number }).volumeMm3
    expect(plain.details.openingCount).toBe(0)

    const withOpening = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'opening.step'),
      connectors: [
        {
          id: 'J1',
          kind: 'power-input',
          edge: 'front',
          positionMm: 5,
          widthMm: 4,
          heightMm: 2,
        },
      ],
    })
    expect(withOpening.passed).toBe(true)
    const details = withOpening.details as {
      openingCount: number
      openings: Record<string, unknown>[]
      volumeMm3: number
    }
    expect(details.openingCount).toBe(1)
    expect(details.openings).toEqual([
      {
        id: 'J1',
        kind: 'power-input',
        edge: 'front',
        positionMm: 5,
        widthMm: 6,
        heightMm: 3,
        zMinMm: 10,
        zMaxMm: 13,
        min: [2, -6, 10],
        max: [8, -4, 13],
      },
    ])
    expect(plainVolume - details.volumeMm3).toBeCloseTo(36, 2)
    expect(withOpening.evidence).toEqual(
      expect.arrayContaining([
        { kind: 'openings', detail: 'J1 (front 6.00 x 3.00 mm)' },
      ]),
    )
    expect(existsSync(join(outDir, 'opening.step'))).toBe(true)

    const overlap = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'overlap.step'),
      connectors: [
        { id: 'J1', edge: 'front', positionMm: 3, widthMm: 4, heightMm: 2 },
        { id: 'J2', edge: 'front', positionMm: 5, widthMm: 4, heightMm: 2 },
      ],
    })
    expect(overlap.passed).toBe(false)
    expect(overlap.errors.map((error) => error.code)).toContain(
      'ENCLOSURE_OPENING_OVERLAP',
    )
    expect(existsSync(join(outDir, 'overlap.step'))).toBe(false)

    const outsideBoard = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'outside.step'),
      connectors: [
        { id: 'J1', edge: 'left', positionMm: 50, widthMm: 4, heightMm: 2 },
      ],
    })
    expect(outsideBoard.passed).toBe(false)
    expect(outsideBoard.errors.map((error) => error.code)).toContain(
      'ENCLOSURE_CONNECTOR_OUTSIDE_BOARD',
    )

    const outOfBounds = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'bounds.step'),
      connectors: [
        { id: 'J1', edge: 'back', positionMm: 5, widthMm: 10, heightMm: 2 },
      ],
      openingMarginMm: 7,
    })
    expect(outOfBounds.passed).toBe(false)
    expect(outOfBounds.errors.map((error) => error.code)).toContain(
      'ENCLOSURE_OPENING_OUT_OF_BOUNDS',
    )

    const duplicate = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'duplicate.step'),
      connectors: [
        { id: 'J1', edge: 'front', positionMm: 2, widthMm: 2, heightMm: 2 },
        { id: 'J1', edge: 'back', positionMm: 2, widthMm: 2, heightMm: 2 },
      ],
    })
    expect(duplicate.passed).toBe(false)
    expect(duplicate.errors.map((error) => error.code)).toContain(
      'INVALID_ENCLOSURE_INPUT',
    )
  }, 30_000)

  itCad('cuts ventilation slot arrays into enclosure side walls', async () => {
    const { tools } = setup({ pythonPath: CAD_PYTHON! })
    const outDir = mkdtempSync(join(tmpdir(), 'magni-vents-'))
    const boardStepPath = join(FIXTURES_DIR, 'part-a.step')
    const envelope = { min: [-50, -50, -20], max: [50, 50, 20] }

    const plain = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'plain.step'),
    })
    expect(plain.passed).toBe(true)
    const plainVolume = (plain.details as { volumeMm3: number }).volumeMm3
    const outer = (plain.details as { outer: { min: number[]; max: number[] } }).outer
    const centerX = (outer.min[0]! + outer.max[0]!) / 2

    const vented = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'vented.step'),
      ventilation: { edges: ['left', 'right'], perEdge: 3, slotWidthMm: 2, slotHeightMm: 4 },
    })
    expect(vented.passed).toBe(true)
    const details = vented.details as {
      ventCount: number
      vents: { id: string; edge: string; widthMm: number; heightMm: number }[]
      volumeMm3: number
    }
    expect(details.ventCount).toBe(6)
    expect(details.vents.map((vent) => vent.id)).toEqual([
      'vent-left-1',
      'vent-left-2',
      'vent-left-3',
      'vent-right-1',
      'vent-right-2',
      'vent-right-3',
    ])
    expect(details.vents[0]).toMatchObject({ edge: 'left', widthMm: 2, heightMm: 4 })
    expect(plainVolume - details.volumeMm3).toBeCloseTo(6 * 2 * 4 * 2, 2)
    expect(vented.evidence).toEqual(
      expect.arrayContaining([
        { kind: 'ventilation', detail: '6 slot(s) on left, right (2.00 x 4.00 mm)' },
      ]),
    )

    const overlap = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'vent-overlap.step'),
      ventilation: { edges: ['front'], perEdge: 1, slotWidthMm: 4, slotHeightMm: 15 },
      connectors: [
        { id: 'J1', edge: 'front', positionMm: centerX, widthMm: 4, heightMm: 2 },
      ],
    })
    expect(overlap.passed).toBe(false)
    expect(overlap.errors.map((error) => error.code)).toContain('ENCLOSURE_VENT_OVERLAP')
    expect(existsSync(join(outDir, 'vent-overlap.step'))).toBe(false)

    const outOfBounds = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'vent-bounds.step'),
      ventilation: { edges: ['left'], perEdge: 20, slotWidthMm: 10, slotHeightMm: 4 },
    })
    expect(outOfBounds.passed).toBe(false)
    expect(outOfBounds.errors.map((error) => error.code)).toContain(
      'ENCLOSURE_VENT_OUT_OF_BOUNDS',
    )
  }, 30_000)

  itCad('generates an optional flat lid and counts its thickness in the envelope', async () => {
    const { tools } = setup({ pythonPath: CAD_PYTHON! })
    const outDir = mkdtempSync(join(tmpdir(), 'magni-lid-'))
    const boardStepPath = join(FIXTURES_DIR, 'part-a.step')
    const envelope = { min: [-50, -50, -20], max: [50, 50, 20] }

    const plain = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'plain.step'),
    })
    expect(plain.passed).toBe(true)
    const outer = (plain.details as { outer: { min: number[]; max: number[] } }).outer

    const withLid = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'lid.step'),
      lid: { thicknessMm: 2 },
    })
    expect(withLid.passed).toBe(true)
    const lid = (withLid.details as {
      lidPath: string
      lid: {
        path: string
        thicknessMm: number
        bytes: number
        volumeMm3: number
        outer: { min: number[]; max: number[] }
      }
    }).lid
    expect(lid.path).toBe(join(outDir, 'lid-lid.step'))
    expect(lid.thicknessMm).toBe(2)
    expect(lid.bytes).toBeGreaterThan(0)
    expect(existsSync(lid.path)).toBe(true)
    expect((withLid.details as { lid: { vents: boolean; ventCount: number } }).lid).toMatchObject({
      vents: false,
      ventCount: 0,
    })

    const ventedLid = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'vented-lid.step'),
      lid: { thicknessMm: 2, vents: true },
    })
    expect(ventedLid.passed).toBe(true)
    const ventedDetails = ventedLid.details as {
      lid: {
        path: string
        vents: boolean
        ventCount: number
        ventSlots: { id: string; centerMm: number[]; widthMm: number; lengthMm: number }[]
        volumeMm3: number
        bytes: number
      }
    }
    expect(ventedDetails.lid.vents).toBe(true)
    expect(ventedDetails.lid.ventCount).toBeGreaterThan(0)
    expect(ventedDetails.lid.ventSlots).toHaveLength(ventedDetails.lid.ventCount)
    expect(ventedDetails.lid.volumeMm3).toBeLessThan(lid.volumeMm3)
    expect(existsSync(ventedDetails.lid.path)).toBe(true)
    expect(ventedLid.evidence).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          kind: 'lid',
          detail: expect.stringContaining('vent(s)'),
        }),
      ]),
    )
    expect(lid.outer.min[2]).toBeCloseTo(outer.max[2]!, 3)
    expect(lid.outer.max[2]).toBeCloseTo(outer.max[2]! + 2, 3)
    expect(withLid.evidence).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ kind: 'lid' }),
      ]),
    )

    const tight = await run(tools, 'magni_generate_enclosure', {
      envelope: {
        min: [-50, -50, -20],
        max: [50, 50, outer.max[2]! + 1],
      },
      boardStepPath,
      outputPath: join(outDir, 'tight.step'),
      lid: { thicknessMm: 2 },
    })
    expect(tight.passed).toBe(false)
    expect(tight.errors.map((error) => error.code)).toContain(
      'ENCLOSURE_ENVELOPE_TOO_SMALL',
    )
    expect(existsSync(join(outDir, 'tight.step'))).toBe(false)
    expect(existsSync(join(outDir, 'tight-lid.step'))).toBe(false)

    const invalid = await run(tools, 'magni_generate_enclosure', {
      envelope,
      boardStepPath,
      outputPath: join(outDir, 'bad.step'),
      lid: { thicknessMm: 0 },
    })
    expect(invalid.passed).toBe(false)
    expect(invalid.errors.map((error) => error.code)).toContain('INVALID_ENCLOSURE_INPUT')
  }, 30_000)

  it('returns ENCLOSURE_SOURCE_MISSING for a missing board STEP', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_generate_enclosure', {
      envelope: { min: [-50, -50, -20], max: [50, 50, 20] },
      boardStepPath: '/tmp/hermod-missing-board.step',
      outputPath: '/tmp/hermod-missing-enclosure.step',
    })

    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('ENCLOSURE_SOURCE_MISSING')
  })

  it('returns DRAWING_SOURCE_MISSING for a missing STEP source', async () => {
    const { tools } = setup()
    const result = await run(tools, 'magni_export_drawing', {
      stepPath: '/tmp/hermod-missing.step',
      outputPath: '/tmp/hermod-missing-drawing.svg',
    })

    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('DRAWING_SOURCE_MISSING')
  })

  it('rejects unknown drawing views at the schema boundary', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'magni_export_drawing')

    await expect(
      tool!.execute({ stepPath: join(FIXTURES_DIR, 'part-a.step'), view: 'back' }, exec()),
    ).rejects.toThrow(/view/)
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
