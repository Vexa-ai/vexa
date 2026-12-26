/**
 * Who was at the meeting, on every platform, through the bot's real page code: somebody who never speaks, somebody
 * who leaves early, somebody who joins late, somebody who stays a moment, and never the bot.
 *
 * The page is jsdom with the bundle the bot injects; the bridge's functions run in it as Playwright runs them.
 * Run: npx tsx src/capture/tests/who-was-there.test.ts
 */
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { startCaptureBridge } from '../bridge.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { createRetainedContextCollector } from '../../orchestrator/retained-context.js';
import type { BotPipeline } from '../../transcription/lane.js';
import type { Invocation } from '../../config/index.js';

const BOT_DIR = join(dirname(fileURLToPath(import.meta.url)), '../../..');
const BUNDLE = join(BOT_DIR, 'dist', 'browser-utils.global.js');
if (!existsSync(BUNDLE)) {
  console.error(`❌ missing ${BUNDLE} — build the capture bundle first (pnpm --filter @vexa/bot build).`);
  process.exit(1);
}
// jsdom is the page reader tests' dependency; it is taken from there.
const { JSDOM } = createRequire(join(BOT_DIR, 'modules', 'gmeet-capture', 'package.json'))('jsdom');
const BOT = 'Vexa Notes';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** The page of each platform with these people in it, as a script that puts it there. The bot's own name is drawn
 *  with two spaces, which a page shows as one. */
const drawn = (people: string[], tile: (name: string, i: number) => string): string =>
  `document.body.innerHTML = ${JSON.stringify(['Vexa  Notes', ...people].map(tile).join(''))}`;
const PAGES: Record<string, (people: string[]) => string> = {
  google_meet: (people) => drawn(people, (n, i) =>
    `<div data-participant-id="p${n.length}${n[0]}"${i === 0 ? ` data-self-name="${n}"` : ''}><span class="notranslate">${n}</span></div>`),
  teams: (people) => drawn(people, (n) =>
    `<div data-tid="participant-tile-${n[0]}"><div data-stream-type="Video" data-tid="${n}"><div data-tid="voice-level-stream-outline"></div></div></div>`),
  zoom: (people) => drawn(people, (n) =>
    `<div class="gallery"><div class="video-avatar__avatar-footer"><span>${n}</span></div></div>`),
  jitsi: (people) => `(() => {
    const state = { 'features/base/participants': {
      local: { id: 'me', name: ${JSON.stringify(BOT)} },
      remote: new Map([...${JSON.stringify(people)}.map((name, i) => [name, { id: name, name }]),
        ['video', { id: 'video', name: 'A shared video', fakeParticipant: 'SharedVideo' }]]) } };
    window.APP = { store: { getState: () => state } };
  })()`,
};

/** What jsdom lacks and the capture code asks for: sound, and the escape of a class name. */
const SHIMS = `
  globalThis.__name = (t) => t;
  globalThis.CSS = { escape: (s) => s };
  const node = () => ({ connect() {}, disconnect() {}, gain: { value: 0 }, stream: { getAudioTracks: () => [] } });
  globalThis.AudioContext = class {
    constructor() { this.destination = {}; this.state = 'running'; this.sampleRate = 16000; }
    async resume() {} async close() {}
    createMediaStreamSource() { return node(); } createMediaStreamDestination() { return node(); }
    createScriptProcessor() { return node(); } createGain() { return node(); }
  };`;

async function attendance(platform: string): Promise<string[]> {
  const dom = new JSDOM('<!doctype html><html><body></body></html>', { runScripts: 'outside-only', pretendToBeVisual: true });
  const { window } = dom;
  window.eval(SHIMS);
  window.eval(readFileSync(BUNDLE, 'utf8'));
  const page = {
    async exposeFunction(name: string, fn: unknown): Promise<void> { window[name] = fn; },
    async evaluate(fn: unknown, arg?: unknown): Promise<unknown> { return window.eval(`(${String(fn)})`)(arg); },
  } as never;
  const show = (people: string[]) => window.eval(PAGES[platform](people));
  show(['Silent Sam', 'Early Eve']);
  const collector = createRetainedContextCollector({ selfName: BOT, source: 'dom-active' });
  const pipeline: BotPipeline = {
    async start() { /* stub */ }, async stop() { /* stub */ },
    feedAudio() { /* stub */ }, feedMixedAudio() { /* stub */ }, recordHint() { /* stub */ },
  };
  const inv = {
    platform, meetingUrl: 'https://fixture.test/m', botName: BOT, redisUrl: 'redis://localhost:6379', transcribeEnabled: false,
  } as Invocation;
  const stop = await startCaptureBridge(page, inv, pipeline, createRefusalGate(), undefined, undefined, undefined, collector);
  await sleep(700);
  show(['Silent Sam', 'Brief Bo']);
  await sleep(2_600);
  show(['Silent Sam', 'Late Lee']);
  await sleep(3_000);
  await stop();
  window.close();
  return (collector.report()?.retained_context.participants ?? []).map((p) => p.display_name).sort();
}

await Promise.all(Object.keys(PAGES).map(async (platform) => {
  const names = await attendance(platform);
  check(`${platform}: everybody who was there, silent, early, brief and late, and not the bot`,
    names.join() === 'Brief Bo,Early Eve,Late Lee,Silent Sam', JSON.stringify(names));
}));
console.log(failed === 0 ? '\n✅ who was there: all green' : `\n❌ who was there: ${failed} failure(s)`);
process.exit(failed === 0 ? 0 : 1);
