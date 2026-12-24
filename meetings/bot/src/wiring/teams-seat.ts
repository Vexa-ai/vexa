/**
 * The bot's seat in a Teams call, which may move once from the page it joined on to a second page
 * (join/second-entry.ts decides when). Everything that works on "the meeting page" works on the page in use.
 *
 * On a move the first page stops its capture and its recorder, leaves the call and closes, and the second page starts
 * its own. The transcription engine, the recording, the meeting and its lifecycle go on: nothing is reported as a new
 * join, and no second bot is started.
 */
import type { Page } from '@vexa/remote-browser';
import { pageInUse } from '../capture/page-in-use.js';
import { createSecondEntry, type SecondEntryReport, type SecondSeat } from '../join/second-entry.js';
import type { RemoteAudioActivitySnapshot } from '../orchestrator/aloneness/activity-tap.js';
import type { JoinDriver, JoinOutcome } from '../orchestrator/ports.js';

type Stop = () => Promise<void>;
/** Starts a part on the page given, and returns what stops it there. */
type Attach = (page: Page) => Promise<Stop>;

/** The longest wait for a part to stop on the page the bot leaves: that page closes anyway. */
const HALT_LIMIT_MS = 3000;

export interface TeamsSeat {
  /** Stands for the page in use, for whatever keeps a page for the whole meeting. */
  page: Page;
  /** The driver of the page in use. */
  join: JoinDriver;
  /** Start capture now, and again on the second page. The watch for a missing stream starts with it. */
  startCapture(attach: Attach): Promise<Stop>;
  /** The same for the recorder. */
  startRecording(attach: Attach): Promise<Stop>;
  /** True while the bot leaves its first page. What that page's recorder still sends belongs to no recording: the
   *  second page's recorder starts one from its first chunk. */
  moving(): boolean;
  /** The page in use crashed. A crash of a page the bot has left, or was not let in on yet, is not one. */
  onCrash(cb: () => void): void;
  secondEntry(): SecondEntryReport | undefined;
}

export function createTeamsSeat(options: {
  waitMs: number;
  first: Page;
  driver: JoinDriver;
  /** A blank page in the same browser, on which Teams' config is not rewritten. */
  openPage(): Promise<Page>;
  driverFor(page: Page): JoinDriver;
  snapshot(): RemoteAudioActivitySnapshot;
  recorded(): boolean;
  freeMemory?(): number | undefined;
  now?: () => number;
  log?: (message: string) => void;
}): TeamsSeat {
  const log = options.log ?? ((message: string) => console.log(`[bot] second entry: ${message}`));
  const inUse = pageInUse(options.first);
  let driver = options.driver;
  let crashed: (() => void) | undefined;
  let removal: { cb: () => void; stop: () => void } | undefined;
  let moving = false;
  const capture: { attach?: Attach; stop?: Stop } = {};
  const recorder: { attach?: Attach; stop?: Stop } = {};

  const start = async (part: typeof capture): Promise<void> => { if (part.attach) part.stop = await part.attach(inUse.current()); };
  const halt = async (part: typeof capture): Promise<void> => { const stop = part.stop; part.stop = undefined; await stop?.(); };
  /** Stop a part on the page being left, which may be gone or no longer answer. */
  const haltLeft = async (part: typeof capture): Promise<void> => {
    let limit: ReturnType<typeof setTimeout> | undefined;
    await Promise.race([
      halt(part).catch(() => { /* the page is gone */ }),
      new Promise<void>((resolve) => { limit = setTimeout(resolve, HALT_LIMIT_MS); }),
    ]);
    clearTimeout(limit);
  };
  const watchCrash = (page: Page): void => { page.on('crash', () => { if (inUse.current() === page) crashed?.(); }); };
  const watchRemoval = (cb: () => void): void => {
    // A check under way when the watch is stopped may still answer: the first page's own leave is not a removal.
    let watching = true;
    const stop = driver.onRemoval(() => { if (watching) cb(); });
    removal = { cb, stop: () => { watching = false; stop(); } };
  };

  const moveTo = async (page: Page, next: JoinDriver): Promise<void> => {
    moving = true;
    const left = driver;
    const watched = removal?.cb;
    removal?.stop();
    inUse.use(page);
    driver = next;
    if (watched) watchRemoval(watched);
    // Each was started with the first page itself, not with the page in use, and so stops there.
    await haltLeft(recorder);
    await haltLeft(capture);
    const gone = left.withdraw('second_entry').catch(() => { /* best-effort: withdraw closes the page */ });
    try { await start(capture); } catch (e) { log(`capture did not start on the second page: ${String(e)}`); }
    await gone;
    moving = false;
    try { await start(recorder); } catch (e) { log(`the recorder did not start on the second page: ${String(e)}`); }
  };

  const ask = async (): Promise<SecondSeat> => {
    const page = await options.openPage();
    watchCrash(page);
    const next = options.driverFor(page);
    // Its states are no news of the meeting: the bot is in the call already.
    const answer = next.join((status) => { log(`second page: ${status}`); })
      .then((r): JoinOutcome => (typeof r === 'string' ? r : r.outcome));
    return {
      answer,
      async withdraw() {
        await next.withdraw('second_entry_withdrawn');
        await inUse.current().bringToFront().catch(() => { /* only what is shown on the display */ });
      },
      takeOver: () => moveTo(page, next),
    };
  };

  const entry = createSecondEntry({
    waitMs: options.waitMs, snapshot: options.snapshot, recorded: options.recorded, freeMemory: options.freeMemory, ask, now: options.now, log });
  watchCrash(options.first);

  return {
    page: inUse.page,
    join: {
      join: (report) => driver.join(report),
      lastSignals: () => driver.lastSignals?.(),
      screenshot: async () => driver.screenshot?.(),
      onRemoval(cb) {
        watchRemoval(cb);
        return () => {
          removal?.stop();
          removal = undefined;
          void entry.stop();      // the meeting is over: take a pending request back at once
        };
      },
      async leave(reason) { await entry.stop(); await driver.leave(reason); },
      async withdraw(reason) { await entry.stop(); await driver.withdraw(reason); },
    },
    async startCapture(attach) {
      capture.attach = attach;
      entry.start();
      await start(capture);
      return async () => { await entry.stop(); await halt(capture); };
    },
    async startRecording(attach) {
      recorder.attach = attach;
      await start(recorder);
      return () => halt(recorder);
    },
    moving: () => moving,
    onCrash(cb) { crashed = cb; },
    secondEntry: () => entry.report(),
  };
}
