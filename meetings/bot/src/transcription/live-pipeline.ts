/**
 * The pipeline the orchestrator starts once the bot is admitted: attach capture, attach recording, start the
 * transcription engine. Its start() always resolves.
 */
import type { Pipeline } from '../orchestrator/ports.js';
import { stopSourceThenEngine } from '../orchestrator/bounded.js';

/** The post-admission subsystem stages createLivePipeline sequences (used in fault labels). */
export type LiveStage = 'capture-start' | 'recording-start' | 'engine-start';

/**
 * Serialize a thrown value for a LOG LINE. Prefer the stack (names the throwing frame), else
 * `name: message`, else a safe JSON — never `String(e)` (a DOM Event → "[object Event]", which hides
 * what was thrown) and never bare `JSON.stringify` (throws on cycles).
 */
export function serr(e: unknown): string {
  const x = e as { message?: string; stack?: string; name?: string } | null | undefined;
  if (x?.stack) return x.stack;
  if (x?.message) return `${x.name ?? 'Error'}: ${x.message}`;
  try { return `non-error throw: ${JSON.stringify(e)}`; }
  catch { return `non-error throw: ${String(e)}`; }
}

export interface LivePipelineDeps {
  /** Attach the page-side capture; returns its teardown. Best-effort — a throw DEGRADES, never evicts. */
  startCapture: () => Promise<() => Promise<void>>;
  /** Attach the page-side recording (optional); returns its teardown. Best-effort. */
  startRecording?: () => Promise<() => Promise<void>>;
  /** The transcription engine (the BotPipeline). Its start() failure is non-fatal + retried. */
  engine: Pipeline;
  /** Loud fault sink — which stage failed + the raw error (wired to console.error(serr) + publishFault). */
  onFault: (stage: LiveStage, e: unknown) => void;
  /** Bounded retry for engine start (the segmentation model's load may fail, and a retry loads it again). Default 3 attempts, 2s apart. */
  retry?: { attempts: number; delayMs: number };
}

/**
 * The pipeline started once the bot is admitted: page capture, page recording and the engine, as one
 * Pipeline whose start() always resolves. The orchestrator ends the meeting on any start() throw, so a
 * failure the bot can live with goes to `onFault` (console, and the transcript fault publisher that
 * shows it on the meeting page) and the bot stays. It takes thunks and imports no browser;
 * wiring/browser-meeting.ts and wiring/meeting-backend.ts give it the real ones.
 */
export function createLivePipeline(deps: LivePipelineDeps): Pipeline {
  const { startCapture, startRecording, engine, onFault } = deps;
  const maxAttempts = Math.max(1, deps.retry?.attempts ?? 3);
  const delayMs = Math.max(0, deps.retry?.delayMs ?? 2000);

  let stopCapture: (() => Promise<void>) | null = null;
  let stopRecording: (() => Promise<void>) | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let stopped = false;

  // Engine start with bounded background retry: the FIRST attempt is awaited by start() (so start()
  // resolves promptly — the bot is already seated); later attempts fire on a timer without ever
  // rejecting start(). A transient/slow model load thus self-heals without evicting the bot.
  const tryEngineStart = async (attempt: number): Promise<void> => {
    try {
      await engine.start();
    } catch (e) {
      onFault('engine-start', e);
      if (stopped || attempt >= maxAttempts) return;   // give up (already published loud); bot STAYS
      retryTimer = setTimeout(() => { retryTimer = null; void tryEngineStart(attempt + 1); }, delayMs);
    }
  };

  /** Take down what is attached. Called again when the session ended while a start was under way: stop() ran before
   *  there was anything to take down, and nothing more may start. */
  const detach = async (): Promise<void> => {
    const sc = stopCapture; stopCapture = null;
    if (sc) await sc().catch(() => { /* best-effort — page may be closing */ });
    const sr = stopRecording; stopRecording = null;
    if (sr) await sr().catch(() => { /* best-effort — flush the final chunk → master assembly */ });
  };

  return {
    async start(): Promise<void> {
      // capture-start — best-effort (a page media Event / exposeFunction reject must not evict).
      try { stopCapture = await startCapture(); }
      catch (e) { onFault('capture-start', e); }
      if (stopped) return detach();
      // recording-start — best-effort.
      if (startRecording) {
        try { stopRecording = await startRecording(); }
        catch (e) { onFault('recording-start', e); }
        if (stopped) return detach();
      }
      // engine-start — non-fatal degrade + bounded retry (the segmentation model's load may fail).
      await tryEngineStart(1);
      // NOTHING rethrows ⇒ the orchestrator never sees a pipeline.start() throw ⇒ no self-evict.
    },
    async stop(budgetMs?: number): Promise<void> {
      stopped = true;
      if (retryTimer) { clearTimeout(retryTimer); retryTimer = null; }
      await stopSourceThenEngine(detach, engine, budgetMs);
    },
    async stopCapture(): Promise<void> {
      stopped = true;
      if (retryTimer) { clearTimeout(retryTimer); retryTimer = null; }
      await detach();
    },
  };
}
