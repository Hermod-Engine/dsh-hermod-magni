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
