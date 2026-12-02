import type { JsonValue, MagniError, MagniEvidenceItem } from './evidence.js'

/** Cross-plugin executor result; Kvasir consumes it without importing Magni. */
export interface ExecutorResultEvent {
  at: string
  executor: string
  tool: string
  passed: boolean
  library_version: string
  errors: MagniError[]
  evidence: MagniEvidenceItem[]
  details: Record<string, JsonValue>
}

declare module '@deepseek-ai/cordis' {
  interface Events {
    /** An executor finished a tool call, successfully or not. */
    'hermod/executor-result'(event: ExecutorResultEvent): void
  }
}
