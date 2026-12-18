/**
 * Structurally shared mechanical-executor service.
 *
 * Tools and Heimdall both call this service, so gate-driven checks publish
 * `hermod/executor-result` for Kvasir exactly like model-driven calls.
 */

import {
  parseMagniResult,
  runnerFailureResult,
  type MagniResult,
} from './evidence.js'
import type { PythonRunner } from './python-runner.js'

/** Service key Heimdall resolves with `ctx.get('hermodMechanical')`. */
export const MAGNI_SERVICE = 'hermodMechanical'

export interface GeometryCheckRequest {
  parts: unknown[]
  enclosure?: unknown
}

export interface InterferenceCheckRequest {
  components: unknown[]
  enclosure: unknown
}

export interface MeshRequest {
  stepPath?: string
  parts?: { id: string; stepPath: string }[]
  tolerance?: number
  maxTriangles?: number
}

export interface DrawingRequest {
  stepPath?: string
  parts?: { id: string; stepPath: string }[]
  view?: 'iso' | 'front' | 'top' | 'side'
  outputPath?: string
}

/** Connector descriptor used to cut side-wall openings in the enclosure. */
export interface EnclosureConnectorRequest {
  /** Stable connector identifier (for example the board reference `J1`). */
  id: string
  /** Optional connector kind echoed in the opening report. */
  kind?: string
  /** Board edge the opening faces: left=-X, right=+X, front=-Y, back=+Y. */
  edge: 'left' | 'right' | 'front' | 'back'
  /** Center coordinate along that edge in board/STEP millimetres. */
  positionMm: number
  /** Connector width along the edge in millimetres. */
  widthMm: number
  /** Connector height above the board top in millimetres. */
  heightMm: number
}

/** Generate an open-top enclosure shell around a real board STEP. */
export interface EnclosureRequest {
  /** `[x, y, z]` corners; the Python script validates exactly three numbers. */
  envelope: { min: number[]; max: number[] }
  boardStepPath: string
  outputPath?: string
  wallThicknessMm?: number
  clearanceMm?: number
  floorThicknessMm?: number
  supportDiameterMm?: number
  supportHeightMm?: number
  supportInsetMm?: number
  /** Optional connectors that need side-wall openings. */
  connectors?: EnclosureConnectorRequest[]
  /** Extra clearance around each connector opening in millimetres; default 1.0. */
  openingMarginMm?: number
  /** Optional side-wall ventilation slot array. */
  ventilation?: EnclosureVentilationRequest
  /** Optional flat lid resting on the shell top. */
  lid?: EnclosureLidRequest
}

export interface EnclosureLidRequest {
  /** Lid plate thickness in millimetres; default 2.0. */
  thicknessMm?: number
  /** Cut deterministic ventilation slots into the lid; default false. */
  vents?: boolean
}

export interface EnclosureVentilationRequest {
  edges?: ('left' | 'right' | 'front' | 'back')[]
  perEdge?: number
  slotWidthMm?: number
  slotHeightMm?: number
}

/** Worst-case + RSS stack-up request; lengths are millimetres. */
export interface ToleranceRequest {
  dimensions: {
    id: string
    label?: string
    nominal: number
    tolPlus?: number
    tolMinus?: number
  }[]
  requirement: { min?: number; max?: number }
}

export class MagniService {
  readonly #runner: PythonRunner
  readonly #onResult: ((result: MagniResult) => void) | undefined

  constructor(runner: PythonRunner, onResult?: (result: MagniResult) => void) {
    this.#runner = runner
    this.#onResult = onResult
  }

  async #run(
    tool: string,
    script: string,
    input: unknown,
    signal: AbortSignal,
  ): Promise<MagniResult> {
    const result = await this.#runner.run(script, input, signal)
    if (!result.ok) {
      if (result.code === 'ABORTED') signal.throwIfAborted()
      const failure = runnerFailureResult(
        tool,
        result.code,
        result.message,
        result.stderr.length > 0 ? result.stderr : undefined,
      )
      this.#onResult?.(failure)
      return failure
    }
    const parsed = parseMagniResult(result.value)
    this.#onResult?.(parsed)
    return parsed
  }

  async checkEnvironment(signal: AbortSignal): Promise<MagniResult> {
    return await this.#run('magni_check_environment', 'env_probe.py', {}, signal)
  }

  async geometryCheck(
    request: GeometryCheckRequest,
    signal: AbortSignal,
  ): Promise<MagniResult> {
    return await this.#run(
      'magni_geometry_check',
      'step_geometry.py',
      {
        parts: request.parts,
        ...(request.enclosure === undefined ? {} : { enclosure: request.enclosure }),
      },
      signal,
    )
  }

  async interferenceCheck(
    request: InterferenceCheckRequest,
    signal: AbortSignal,
  ): Promise<MagniResult> {
    return await this.#run(
      'magni_interference_check',
      'interference.py',
      { components: request.components, enclosure: request.enclosure },
      signal,
    )
  }

  async feaCheck(input: unknown, signal: AbortSignal): Promise<MagniResult> {
    return await this.#run('magni_fea_check', 'fea_beam.py', input, signal)
  }

  async thermalCheck(input: unknown, signal: AbortSignal): Promise<MagniResult> {
    return await this.#run('magni_thermal_check', 'thermal.py', input, signal)
  }

  /** Closed-form tolerance stack-up; no CAD kernel required. */
  async toleranceCheck(
    request: ToleranceRequest,
    signal: AbortSignal,
  ): Promise<MagniResult> {
    return await this.#run('magni_tolerance_check', 'tolerance_check.py', request, signal)
  }

  /** Project one STEP shape or assembly to a hidden-line SVG drawing. */
  async exportDrawing(request: DrawingRequest, signal: AbortSignal): Promise<MagniResult> {
    return await this.#run(
      'magni_export_drawing',
      'export_drawing.py',
      {
        ...(request.stepPath === undefined ? {} : { stepPath: request.stepPath }),
        ...(request.parts === undefined ? {} : { parts: request.parts }),
        ...(request.view === undefined ? {} : { view: request.view }),
        ...(request.outputPath === undefined ? {} : { outputPath: request.outputPath }),
      },
      signal,
    )
  }

  /** Build an open-top enclosure shell around a board STEP. */
  async generateEnclosure(
    request: EnclosureRequest,
    signal: AbortSignal,
  ): Promise<MagniResult> {
    return await this.#run(
      'magni_generate_enclosure',
      'generate_enclosure.py',
      {
        envelope: request.envelope,
        boardStepPath: request.boardStepPath,
        ...(request.outputPath === undefined ? {} : { outputPath: request.outputPath }),
        ...(request.wallThicknessMm === undefined
          ? {}
          : { wallThicknessMm: request.wallThicknessMm }),
        ...(request.clearanceMm === undefined ? {} : { clearanceMm: request.clearanceMm }),
        ...(request.floorThicknessMm === undefined
          ? {}
          : { floorThicknessMm: request.floorThicknessMm }),
        ...(request.supportDiameterMm === undefined
          ? {}
          : { supportDiameterMm: request.supportDiameterMm }),
        ...(request.supportHeightMm === undefined
          ? {}
          : { supportHeightMm: request.supportHeightMm }),
        ...(request.supportInsetMm === undefined
          ? {}
          : { supportInsetMm: request.supportInsetMm }),
        ...(request.connectors === undefined ? {} : { connectors: request.connectors }),
        ...(request.openingMarginMm === undefined
          ? {}
          : { openingMarginMm: request.openingMarginMm }),
        ...(request.ventilation === undefined ? {} : { ventilation: request.ventilation }),
        ...(request.lid === undefined ? {} : { lid: request.lid }),
      },
      signal,
    )
  }

  /** Tessellate one STEP shape for the canvas' real-geometry viewer. */
  async exportMesh(request: MeshRequest, signal: AbortSignal): Promise<MagniResult> {
    return await this.#run(
      'magni_export_mesh',
      'step_mesh.py',
      {
        ...(request.stepPath === undefined ? {} : { stepPath: request.stepPath }),
        ...(request.parts === undefined ? {} : { parts: request.parts }),
        ...(request.tolerance === undefined ? {} : { tolerance: request.tolerance }),
        ...(request.maxTriangles === undefined ? {} : { maxTriangles: request.maxTriangles }),
      },
      signal,
    )
  }
}

declare module '@deepseek-ai/cordis' {
  interface Context {
    /** Present when dsh-hermod-magni is mounted. */
    hermodMechanical: MagniService
  }
}
