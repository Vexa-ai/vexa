/**
 * The page and the offscreen document release a microphone that is granted after the stop: the
 * permission prompt can stay open for as long as the person likes. Also the relay, whose extension
 * can go away while the page lives on. Drives the shipped inpage.ts, content.ts and offscreen.ts
 * over stubs.
 * Run: npx tsx src/page-release.test.ts
 */
const g = globalThis as any;
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const settle = async (): Promise<void> => { for (let i = 0; i < 60; i++) await Promise.resolve(); };

// ── stubs ──
const listeners: ((e: any) => void)[] = [];
const posted: any[] = [];
const w: any = g;
w.window = w; w.top = w;
w.addEventListener = (_t: string, f: any) => listeners.push(f);
w.postMessage = (data: any) => { posted.push(data); for (const f of [...listeners]) f({ source: w, data }); };
w.location = { hostname: 'app.zoom.us', pathname: '/wc/1', href: 'https://app.zoom.us/' };
w.localStorage = { getItem: () => null };
const root: any = { dataset: {}, outerHTML: '' };
w.document = { documentElement: root, querySelector: () => null, querySelectorAll: () => [], body: null };
const intervals: (() => void)[] = [];
w.setInterval = (f: () => void) => intervals.push(f);
w.clearInterval = (n: number) => { intervals[n - 1] = () => {}; };
class Track { live = true; stop() { this.live = false; } }
class Mic { track = new Track(); getTracks() { return [this.track]; } getAudioTracks() { return [this.track]; } }
const prompts: { grant: () => Mic }[] = [];
const askMicrophone = () => new Promise<Mic>((res) => prompts.push({ grant: () => { const m = new Mic(); res(m); return m; } }));
Object.defineProperty(g, 'navigator', { configurable: true, value: { mediaDevices: { getUserMedia: askMicrophone } } });
let workletFails = false;
const nodes: any[] = [];
w.AudioContext = class {
  closed = false; destination = {};
  audioWorklet = { addModule: async () => { if (workletFails) throw new Error('blocked'); } };
  createMediaStreamSource() { return { connect() {} }; }
  close() { this.closed = true; }
};
w.AudioWorkletNode = class { port: any = {}; constructor() { nodes.push(this); } connect() {} };
w.MediaStream = Mic;
w.MutationObserver = class { observe() {} disconnect() {} };
const extensionListeners: any[] = [];
const relayed: any[] = [];
w.chrome = {
  runtime: {
    id: 'ext', getURL: (p: string) => p, onMessage: { addListener: (f: any) => extensionListeners.push(f) },
    async sendMessage(m: any) { relayed.push(m); return { ok: true }; },
  },
};
const command = async (c: string) => { w.postMessage({ __vexaControl: true, command: c }); await settle(); };
const speak = (n: any) => { posted.length = 0; n.port.onmessage?.({ data: new Float32Array([0.5]) }); return posted.filter((p) => p.type === 'audio').length; };

async function main() {
  await import('./inpage.js');
  await settle();

  console.log('\n=== the page ===');
  await command('vexa-start');
  await command('vexa-stop');
  const late = prompts[0].grant();
  await settle();
  check('stopped while the permission prompt was open → released when granted', !late.track.live);
  check('and no audio is captured', nodes.length === 0);

  await command('vexa-start');
  await command('vexa-stop');
  await command('vexa-start');
  const stale = prompts[1].grant();
  const wanted = prompts[2].grant();
  await settle();
  check('stopped and started during the prompt → one microphone', !stale.track.live && wanted.track.live);
  check('which is captured', nodes.length === 1 && speak(nodes[0]) === 1);
  await command('vexa-stop');
  check('a stop releases it', !wanted.track.live && speak(nodes[0]) === 0);

  workletFails = true;
  await command('vexa-start');
  const useless = prompts[3].grant();
  await settle();
  check('capture that cannot be set up releases the microphone', !useless.track.live);
  await command('vexa-stop');
  workletFails = false;

  await command('vexa-start');
  const superseded = prompts[4];
  w.__vexaCaptureEpoch++;   // a newer copy took the page over
  const unwanted = superseded.grant();
  await settle();
  check('a page copy that was replaced during the prompt releases it', !unwanted.track.live);
  w.__vexaCaptureEpoch--;
  await command('vexa-stop');

  console.log('\n=== the relay, when the extension goes away ===');
  await import('./content.js');
  await command('vexa-start');
  const open = prompts[5].grant();
  await settle();
  relayed.length = 0;
  speak(nodes[nodes.length - 1]);
  check('audio is relayed while the extension runs', relayed.some((m) => m.type === 'audio') && open.track.live);
  const own = root.dataset.vexaRelay;
  w.chrome.runtime.id = undefined;
  [...intervals].forEach((f) => f());
  await settle();
  check('extension switched off or removed → the page is released', !open.track.live);
  w.chrome.runtime.id = 'ext';

  // A newer copy of the relay has the page: the old one goes silent and stops nothing.
  await import('./content.js?second' as string);
  await command('vexa-start');
  const kept = prompts[6].grant();
  await settle();
  root.dataset.vexaRelay = 'newer';
  [...intervals].forEach((f) => f());
  await settle();
  relayed.length = 0;
  speak(nodes[nodes.length - 1]);
  check('replaced by a newer relay → silent, and the capture goes on', own !== 'newer' && kept.track.live && relayed.length === 0);
  await command('vexa-stop');

  console.log('\n=== the offscreen document ===');
  extensionListeners.length = 0;
  await import('./offscreen.js');
  const ask = (m: any) => { let answer: any; extensionListeners[0](m, {}, (r: any) => { answer = r; }); return () => answer; };
  for (const [what, on, off] of [['voice note', 'NOTE_CAPTURE_START', 'NOTE_CAPTURE_STOP'], ['tab audio', 'TAB_CAPTURE_START', 'TAB_CAPTURE_STOP']]) {
    const answer = ask({ type: on, streamId: 's' });
    await settle();
    ask({ type: off });
    const given = prompts[prompts.length - 1].grant();
    await settle();
    check(`${what}: stopped while it was opening → released`, !given.track.live && answer()?.ok === false, JSON.stringify(answer()));
  }
  ask({ type: 'NOTE_CAPTURE_START' });
  const noteMic = prompts[prompts.length - 1].grant();
  await settle();
  check('voice note: open while it runs', noteMic.track.live);
  ask({ type: 'NOTE_CAPTURE_STOP' });
  check('voice note: released by a stop', !noteMic.track.live);

  if (failed) throw new Error(`page-release: ${failed} check(s) failed`);
  console.log('\n✅ page-release: a microphone granted too late, or left without an extension, is released.');
}
main().catch((e) => { throw e; });
export {};
