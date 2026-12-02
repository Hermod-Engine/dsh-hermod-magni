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
import {
  createCheckEnvironmentTool,
  createGeometryCheckTool,
  createInterferenceCheckTool,
} from './tools.js'

export const name = 'hermod-magni'
export const inject = ['tools']

export { Config }

export { PythonRunner } from './python-runner.js'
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
  createGeometryCheckTool,
  createInterferenceCheckTool,
} from './tools.js'
export type { MagniToolDeps } from './tools.js'
export type { ExecutorResultEvent } from './events.js'

export function apply(ctx: Context, config: Config): void {
  const runner = new PythonRunner(config)
  ctx.effect(() => () => runner.dispose())

  const onResult = (result: MagniResult): void => {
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

  const deps = { runner, onResult }
  ctx.tools.register(createCheckEnvironmentTool(deps))
  ctx.tools.register(createInterferenceCheckTool(deps))
  ctx.tools.register(createGeometryCheckTool(deps))

  ctx.logger(name).info(
    'registered magni_check_environment, magni_interference_check, and magni_geometry_check (python=%s, scripts=%s)',
    config.pythonPath,
    config.scriptsDir,
  )
}
