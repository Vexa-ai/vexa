/**
 * The lobby's microphone and camera toggles never hold up the knock.
 *
 * Meet can lay a notice over them. The browser's click then waits for a free point, 30 s by default, and
 * a knock with both toggles covered took more than a minute.
 *
 * WHAT THIS FILE PINS
 *   1. A covered toggle is pressed by an event sent to the element, and its own label says it is off.
 *   2. A covered toggle that ignores the event costs at most the short waits, and the bot still knocks.
 *   3. A free toggle is pressed once, also when Meet relabels it late: a second press would switch it on.
 *   4. «Ask to join» keeps the browser's own click with its own waits.
 *
 * The page is a stand-in (no browser, no Google) and time is the test clock's.
 * Run: npx tsx src/googlemeet/tests/lobby-toggles.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import {
  googleCameraButtonSelectors, googleJoinButtonSelectors, googleMicrophoneButtonSelectors, googleNameInputSelectors,
} from '../selectors';
import { passGuestLobby } from '../guest-lobby';
import { openLobbyInput } from '../lobby-input';

let passed = 0, failed = 0;
function assert(cond: boolean, msg: string): void {
  if (cond) { passed++; console.log(`  PASS  ${msg}`); } else { failed++; console.log(`  FAIL  ${msg}`); }
}

const MIC = googleMicrophoneButtonSelectors[0];
const CAMERA = googleCameraButtonSelectors[0];
const NAME = googleNameInputSelectors[0];
const ASK = googleJoinButtonSelectors[0];
const PLAYWRIGHT_DEFAULT_MS = 30_000;

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

function mockLobby(o: { covered: boolean; ignoresEvents?: boolean; relabelMs?: number }) {
  const on: Record<string, boolean> = { [MIC]: true, [CAMERA]: true };
  const presses: string[] = [];
  const askClicks: unknown[][] = [];
  let name = '';
  const shown = (sel: string) => on[sel] ?? (sel === NAME || sel === ASK);
  const flip = (sel: string) => { setTimeout(() => { on[sel] = !on[sel]; }, o.relabelMs ?? 1); };
  const toggle = (sel: string) => ({
    click: async (options: { timeout?: number } = {}) => {
      if (o.covered) {
        await sleep(options.timeout ?? PLAYWRIGHT_DEFAULT_MS);
        throw new Error('Timeout exceeded: another element intercepts pointer events');
      }
      presses.push(`click ${sel}`);
      flip(sel);
    },
    dispatchEvent: async (type: string) => {
      presses.push(`event ${type} ${sel}`);
      if (!o.ignoresEvents) flip(sel);
    },
  });
  const handles: Record<string, unknown> = {
    [MIC]: toggle(MIC),
    [CAMERA]: toggle(CAMERA),
    [NAME]: { inputValue: async () => name },
    [ASK]: { click: async (...args: unknown[]) => { askClicks.push(args); } },
  };
  const page = {
    url: () => 'https://meet.google.com/abc-defg-hij',
    fill: async (_sel: string, text: string) => { name = text; },
    screenshot: async () => {},
    waitForTimeout: sleep,
    locator: (sel: string) => ({
      first: () => ({ isVisible: async () => shown(sel), elementHandle: async () => handles[sel] }),
    }),
    waitForSelector: async (sel: string, w: { state?: string; timeout: number }) => {
      const hidden = w.state === 'hidden';
      const deadline = Date.now() + w.timeout;
      while (shown(sel) === hidden) {
        if (Date.now() >= deadline) throw new Error('Timeout exceeded');
        await sleep(10);
      }
      return hidden ? null : handles[sel];
    },
  };
  return { page, on, presses, askClicks };
}

async function knock(lobby: ReturnType<typeof mockLobby>): Promise<number> {
  const input = await openLobbyInput(lobby.page as any, { platform: 'google_meet', uiInteractionMode: 'synthetic' } as any);
  const started = Date.now();
  await passGuestLobby(lobby.page as any, 'Vexa Bot', input, () => async () => {});
  return Date.now() - started;
}

(async () => {
  // 1. covered, and the element takes the event
  {
    const lobby = mockLobby({ covered: true });
    const ms = await knock(lobby);
    assert(!lobby.on[MIC] && !lobby.on[CAMERA], 'covered toggles: both are off');
    assert(lobby.presses.join() === `event click ${MIC},event click ${CAMERA}`, 'covered toggles: one event each, sent to the element');
    assert(ms < 3_000, `covered toggles: the knock is not held up (${ms} ms)`);
    assert(lobby.askClicks.length === 1, 'covered toggles: the bot asks to join');
  }
  // 2. covered, and nothing helps
  {
    const lobby = mockLobby({ covered: true, ignoresEvents: true });
    const ms = await knock(lobby);
    assert(lobby.on[MIC] && lobby.on[CAMERA], 'toggles that ignore the press: both stay on');
    assert(ms < 4_500, `toggles that ignore the press: about 2 s each (${ms} ms for both)`);
    assert(lobby.askClicks.length === 1, 'toggles that ignore the press: the bot still asks to join');
    assert(lobby.askClicks[0]?.length === 0, 'the ask-to-join click has no short timeout');
  }
  // 3. free toggles; the second lobby relabels them only after the bot has stopped looking
  for (const relabelMs of [1, 1_500]) {
    const lobby = mockLobby({ covered: false, relabelMs });
    await knock(lobby);
    await sleep(relabelMs);
    assert(lobby.presses.join() === `click ${MIC},click ${CAMERA}`, `free toggles, relabelled after ${relabelMs} ms: one click each`);
    assert(!lobby.on[MIC] && !lobby.on[CAMERA], `free toggles, relabelled after ${relabelMs} ms: both end off`);
  }
  console.log(`${passed} passed, ${failed} failed`);
  if (failed) process.exit(1);
})();
