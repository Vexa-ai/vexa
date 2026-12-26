/**
 * The dominant-speaker watcher against a fake app state: one start and one end per turn, a heartbeat while the
 * turn lasts, and never the bot itself. Reading the page instead of the state is checked live.
 */
import "../../../../scripts/test-clock.mjs";
import { createJitsiSpeakers, jitsiDominantTileSelectors, jitsiTileNameSelectors } from "../speakers.js";
import { fakeState, sleep } from "./fake-app.js";

let failed = 0;
const check = (name: string, cond: boolean, detail = "") => {
  console.log(`  ${cond ? "✅" : "❌"} ${name}${cond ? "" : "  — " + detail}`);
  if (!cond) failed++;
};

async function main() {
  // ── speakers: dominant transitions → debut/end hint pairs ────────────────────
  const events: Array<{ name: string; isEnd: boolean }> = [];
  const speakers = createJitsiSpeakers({
    selfName: "Vexa",
    pollMs: 10,
    heartbeatMs: 30,
    onSpeaking: (name, _id, isEnd) => events.push({ name, isEnd }),
  });

  fakeState["features/base/participants"].dominantSpeaker = "p1";
  await sleep(40);
  check("speaker start emitted for Alice", events.some((e) => e.name === "Alice" && !e.isEnd), JSON.stringify(events));

  // A STILL-dominant speaker keeps being re-asserted (the binder's heartbeat contract):
  // an open hint turn decays after a grace, so an unchanged speaker must re-emit.
  const assertsBefore = events.filter((e) => e.name === "Alice" && !e.isEnd).length;
  await sleep(100);
  const assertsAfter = events.filter((e) => e.name === "Alice" && !e.isEnd).length;
  check("still-dominant speaker heartbeats", assertsAfter > assertsBefore, `${assertsBefore} → ${assertsAfter}`);

  fakeState["features/base/participants"].dominantSpeaker = "p2";
  await sleep(40);
  check("Alice ended when Bob took over", events.some((e) => e.name === "Alice" && e.isEnd), JSON.stringify(events));
  check("Bob start emitted", events.some((e) => e.name === "Bob" && !e.isEnd), JSON.stringify(events));

  // The bot's own dominant-speaker state is never reported (and ends the previous).
  events.length = 0;
  fakeState["features/base/participants"].dominantSpeaker = "self1";
  await sleep(40);
  check("self (bot) never reported as a speaker", !events.some((e) => e.name === "Vexa"), JSON.stringify(events));
  check("previous speaker ended on self takeover", events.some((e) => e.name === "Bob" && e.isEnd), JSON.stringify(events));

  check("speakers mode = redux", speakers.getState().mode === "redux", speakers.getState().mode ?? "null");
  check("the roster is everybody but the bot, silent people too", speakers.getRoster().sort().join() === "Alice,Bob", speakers.getRoster().join());
  const { remote } = fakeState["features/base/participants"];
  remote.set("p3", { id: "p3", name: "Late Lee" });
  remote.set("v", { id: "v", name: "A shared video", fakeParticipant: "SharedVideo" });
  check("a late joiner is on the roster, a shared video is not", speakers.getRoster().sort().join() === "Alice,Bob,Late Lee", speakers.getRoster().join());
  speakers.destroy();

  // ── the page-reading fallback has selectors ──
  for (const [name, arr] of Object.entries({ jitsiDominantTileSelectors, jitsiTileNameSelectors })) {
    check(`${name} exported non-empty`, Array.isArray(arr) && arr.length > 0);
  }

  if (failed) { console.error(`\n❌ jitsi speakers: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log("\n✅ jitsi speakers: all checks passed");
}

void main();
