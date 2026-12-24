/** The orchestrator folder's one door: the machine, its ports, and what the entry point wires around it. */
export { createOrchestrator, type Orchestrator } from './orchestrator.js';
export type { OrchestratorDeps, RunOptions, MeetingResult } from './run.js';
export { CONTROL_PLANE_UNREACHABLE, CONTROL_PLANE_UNREACHABLE_EXIT } from './reachability-gate.js';
export { deriveMaxActiveMs, processDeadline } from './active-cap.js';
export { teeActs } from './acts-tee.js';
