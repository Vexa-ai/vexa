/**
 * The late "Continue without audio or video?" dialog (Vexa-ai/vexa#467 meets #1780). It opens over an
 * enabled "Join now" after the pre-join controls were found ready, so every press fails until it is
 * cleared. A press that went through keeps the button on screen for a while, as Teams does while it
 * connects: that is a join under way and not a refused pre-join. A button that stays, with no lobby
 * and no meeting, still ends the join.
 *
 * Fabricated page, virtual clock: no browser, no live meeting.
 * Run: npx tsx src/msteams/tests/late-av-question.test.ts
 */
import { assertLeftPreJoin, clearAvConfirmAfterJoinNow, pressJoinNow } from "../join-now";
import { TeamsPreJoinBlockedError } from "../prejoin-blocked";

let now = 1_000_000;
(Date as any).now = () => now;

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail = "") {
  if (ok) { console.log(`  PASS  ${name}`); passed++; }
  else { console.log(`  FAIL  ${name}${detail ? ` (${detail})` : ""}`); failed++; }
}

interface Scene {
  /** When the dialog opens, ms after the press begins (Infinity = never). */
  dialogAt: number;
  /** How long the button stays on screen after a press that went through (Infinity = for good). */
  buttonStaysMs?: number;
  /** Whether the lobby follows once the button goes. */
  lobby?: boolean;
  /** The button cannot be pressed at all. */
  dead?: boolean;
  /** The button takes every press and nothing follows. */
  deaf?: boolean;
  /** The first dismissal of the dialog fails this many times. */
  stuckDismissals?: number;
}

function teamsPage(scene: Scene) {
  const start = now;
  let dismissed = false, stuck = scene.stuckDismissals ?? 0, pressedAt: number | null = null;
  const presses: number[] = [];
  const dialogUp = () => !dismissed && pressedAt === null && now - start >= scene.dialogAt;
  const buttonUp = () => pressedAt === null || now - pressedAt < (scene.buttonStaysMs ?? 0);
  const shown = (sel: string): boolean => {
    if (sel.includes("Continue without")) return dialogUp();
    if (sel.includes("Join now")) return buttonUp();
    if (/let you in/.test(sel)) return Boolean(scene.lobby) && !buttonUp();
    return false;
  };
  const node = (sel: string): any => ({
    first: () => node(sel),
    isVisible: async () => shown(sel),
    isEnabled: async () => true,
    waitFor: async () => { throw new Error("not found"); },
    click: async (opts: { timeout?: number } = {}) => {
      const timeout = opts.timeout ?? 30000;
      const timedOut = () => { now += timeout; return new Error(`locator.click: Timeout ${timeout}ms exceeded.\nCall log: intercepted`); };
      if (sel.includes("Continue without")) {
        if (stuck > 0) { stuck--; throw timedOut(); }
        dismissed = true;
        return;
      }
      // A press during the connecting phase finds the button disabled.
      if (scene.dead || dialogUp() || (pressedAt !== null && !scene.deaf)) throw timedOut();
      pressedAt = now;
      presses.push(now - start);
    },
  });
  const page: any = {
    locator: node,
    waitForTimeout: async (ms: number) => { now += ms; },
    evaluate: async () => null,
    keyboard: { press: async () => {} },
  };
  return { page, presses };
}

/** The same three steps, in the same order, as joinMicrosoftTeams. */
async function join(scene: Scene) {
  const { page, presses } = teamsPage(scene);
  const start = now;
  let error: any = null;
  try {
    const trouble = await pressJoinNow(page, "Vexa Bot");
    const pressedAgain = await clearAvConfirmAfterJoinNow(page);
    if (trouble) await assertLeftPreJoin(page, "Vexa Bot", trouble.pressed || pressedAgain);
  } catch (e) { error = e; }
  return { error, presses, took: now - start };
}

(async () => {
  console.log("\n=== the dialog is up when the press begins ===");
  {
    const r = await join({ dialogAt: 0, buttonStaysMs: 15000, lobby: true });
    check("the join goes on", r.error === null, String(r.error));
    check("pressed once, within 5 s", r.presses.length === 1 && r.presses[0] < 5000, JSON.stringify(r.presses));
  }

  {
    const r = await join({ dialogAt: 0, buttonStaysMs: Infinity });
    check("the button stays, with no lobby and no meeting: the join ends", r.error instanceof TeamsPreJoinBlockedError, String(r.error));
    check("within one minute", r.took < 60000, `${r.took} ms`);
  }

  {
    const r = await join({ dialogAt: 0, buttonStaysMs: Infinity, deaf: true });
    check("a button that takes presses and does nothing: the join ends", r.error instanceof TeamsPreJoinBlockedError, String(r.error));
    check("pressed twice in all", r.presses.length === 2, JSON.stringify(r.presses));
    check("within two minutes", r.took < 120000, `${r.took} ms`);
  }

  console.log("\n=== the dialog cannot be cleared for longer than the press tries go on ===");
  {
    const r = await join({ dialogAt: 0, buttonStaysMs: 15000, lobby: true, stuckDismissals: 4 });
    check("the later press that went through is waited for", r.error === null, String(r.error));
    check("pressed once", r.presses.length === 1, JSON.stringify(r.presses));
  }
  {
    const r = await join({ dialogAt: 0, buttonStaysMs: Infinity, stuckDismissals: 4 });
    check("no lobby and no meeting after it: the join ends", r.error instanceof TeamsPreJoinBlockedError, String(r.error));
    check("within two minutes", r.took < 120000, `${r.took} ms`);
  }

  console.log("\n=== no dialog ===");
  {
    const r = await join({ dialogAt: Infinity, buttonStaysMs: 5000, lobby: true });
    check("the first press joins at once", r.error === null && r.presses[0] === 0, `${r.error} ${JSON.stringify(r.presses)}`);
  }
  {
    const r = await join({ dialogAt: Infinity, dead: true });
    check("a button that cannot be pressed ends the join", r.error instanceof TeamsPreJoinBlockedError, String(r.error));
    check("within one minute", r.took < 60000, `${r.took} ms`);
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  if (failed > 0) process.exit(1);
})();
