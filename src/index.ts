/**
 * Hermod Magni: the mechanical executor.
 *
 * Geometry and simulation math live in `scripts/*.py`. The AABB/keep-out
 * kernel stays available without a CAD install; `step_geometry.py` adds
 * CadQuery/OCP BRep checks for real STEP assemblies.
 */

import type { Context } from '@deepseek-ai/cordis'
import './events.js'
import { Config } from './config.js'
import type { MagniResult } from './evidence.js'
import { PythonRunner } from './python-runner.js'
import { MAGNI_SERVICE, MagniService } from './service.js'
import {
  createCheckEnvironmentTool,
  createExportDrawingTool,
  createExportMeshTool,
  createFeaCheckTool,
  createGenerateEnclosureTool,
  createGeometryCheckTool,
  createInterferenceCheckTool,
  createThermalCheckTool,
  createToleranceCheckTool,
} from './tools.js'

export const name = 'hermod-magni'
export const inject = ['tools']

export { Config }

export { PythonRunner } from './python-runner.js'
export { MAGNI_SERVICE, MagniService } from './service.js'
export type {
  DrawingRequest,
  EnclosureRequest,
  GeometryCheckRequest,
  InterferenceCheckRequest,
  MeshRequest,
  ToleranceRequest,
} from './service.js'
export type {
  PythonRunnerConfig,
  RunnerFailure,
  RunnerFailureCode,
  RunnerResult,
  RunnerSuccess,
} from './python-runner.js'

export {
  MagniContractError,
  isJsonValue,
  parseMagniResult,
  runnerFailureResult,
} from './evidence.js'
export type {
  JsonValue,
  MagniError,
  MagniEvidenceItem,
  MagniResult,
} from './evidence.js'

export {
  createCheckEnvironmentTool,
  createExportDrawingTool,
  createExportMeshTool,
  createFeaCheckTool,
  createGenerateEnclosureTool,
  createGeometryCheckTool,
  createInterferenceCheckTool,
  createThermalCheckTool,
  createToleranceCheckTool,
} from './tools.js'
export type { MagniToolDeps } from './tools.js'
export type { ExecutorResultEvent } from './events.js'

export function apply(ctx: Context, config: Config): void {
  const runner = new PythonRunner(config)
  ctx.effect(() => () => runner.dispose())

  const onResult = (result: MagniResult): void => {
    // Mesh payloads are rendering data, not gate evidence; keep them off the
    // shared executor-event bus so Kvasir never receives megabyte details.
    if (result.tool === 'magni_export_mesh') return
    ctx.emit('hermod/executor-result', {
      at: new Date().toISOString(),
      executor: 'magni',
      tool: result.tool,
      passed: result.passed,
      library_version: result.library_version,
      errors: result.errors,
      evidence: result.evidence,
      details: result.details,
    })
  }

  const service = new MagniService(runner, onResult)
  ctx.provide(MAGNI_SERVICE, service)
  const deps = { service }
  ctx.tools.register(createCheckEnvironmentTool(deps))
  ctx.tools.register(createInterferenceCheckTool(deps))
  ctx.tools.register(createGeometryCheckTool(deps))
  ctx.tools.register(createExportMeshTool(deps))
  ctx.tools.register(createExportDrawingTool(deps))
  ctx.tools.register(createGenerateEnclosureTool(deps))
  ctx.tools.register(createFeaCheckTool(deps))
  ctx.tools.register(createThermalCheckTool(deps))
  ctx.tools.register(createToleranceCheckTool(deps))

  ctx.logger(name).info(
    'registered 8 Magni tools (environment, AABB, STEP geometry, STEP mesh, drawing, enclosure, FEA, thermal; python=%s, scripts=%s)',
    config.pythonPath,
    config.scriptsDir,
  )
}
