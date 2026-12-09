/**
 * teams-codec-guard — a Teams calling config never switches the call to a codec the browser cannot
 * decode, nothing else the page fetches changes, and the bot can say which codec arrived.
 *
 * No browser, no meeting: Node's own fetch types (Response, Request, Headers) stand in for the
 * page's, and the fetch being wrapped is a stub that answers from a table.
 *
 * Run: npx tsx src/teams-codec-guard.test.ts
 */
import {
  installTeamsCodecGuard, teamsCodecGuardStats, isTeamsCallingConfigUrl, disableAudioWasmCodecs,
  rewriteTeamsConfigResponse, readInboundAudioCodecs, inboundAudioVerdict, startInboundCodecWatch,
  type InboundAudioCodec,
} from './teams-codec-guard.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const ORIGIN = 'https://teams.microsoft.com';
/** A config shaped like Teams' (two call-type variants, one already off, one string-typed). */
const satinConfig = () => ({
  SkypeWebMedia: {
    mediaAgent: {
      useInsertableStreams: { enable: true, audioWasmCodec: { enable: true, codec: 'SatinFB' } },
      useInsertableStreamsMultiparty: { audioWasmCodec: { enable: 'true', codec: 'MUCHv2' } },
      useInsertableStreamsOther: { audioWasmCodec: { enable: false, codec: 'MUCHv3' } },
    },
  },
  ECS: { list: [{ audioWasmCodec: { enable: true, codec: 'MUCHv3' } }] },
});
/** A response as fetch hands it to the page: url set, headers from the wire. */
const wire = (url: string, body: string, status = 200, headers: Record<string, string> = {}): Response => {
  const r = new Response(status === 204 ? null : body, { status, headers: { 'content-type': 'application/json', ...headers } });
  Object.defineProperty(r, 'url', { value: url });
  return r;
};

// ── 1) Which requests are the calling config ─────────────────────────────────────────────────────
{
  check('absolute /config/v1/ URL is the calling config',
    isTeamsCallingConfigUrl(`${ORIGIN}/config/v1/Skype/1415_1.1.1.1?environment=prod`));
  check('relative /config/v2/ URL resolves against the page', isTeamsCallingConfigUrl('/config/v2/Teams/x', ORIGIN));
  check('a Request input is read by its url', isTeamsCallingConfigUrl(new Request(`${ORIGIN}/config/v1/Skype/abc`)));
  check('a URL object input is read', isTeamsCallingConfigUrl(new URL(`${ORIGIN}/config/v1/Skype/abc`)));
  check('a path that only CONTAINS /config/v1/ is not the config', !isTeamsCallingConfigUrl(`${ORIGIN}/api/config/v1/x`));
  check('/configuration/v1/ is not the config', !isTeamsCallingConfigUrl(`${ORIGIN}/configuration/v1/x`));
  check('an unparsable input is not the config (no throw)', !isTeamsCallingConfigUrl('http://[', undefined));
}

// ── 2) The rewrite itself ────────────────────────────────────────────────────────────────────────
{
  const cfg = satinConfig();
  const disabled = disableAudioWasmCodecs(cfg);
  check('every enabled audioWasmCodec is switched off, wherever it sits',
    cfg.SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable === false
    && cfg.SkypeWebMedia.mediaAgent.useInsertableStreamsMultiparty.audioWasmCodec.enable === false
    && cfg.ECS.list[0].audioWasmCodec.enable === false, JSON.stringify(cfg));
  check('the disabled blocks are reported by path and codec',
    disabled.length === 3
    && disabled[0].path === 'SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec' && disabled[0].codec === 'SatinFB'
    && disabled.some((d) => d.path === 'ECS.list.0.audioWasmCodec' && d.codec === 'MUCHv3'), JSON.stringify(disabled));
  check('an already-off block is left alone and not reported', !disabled.some((d) => d.path.includes('Other')));
  check('the sibling flags are untouched', cfg.SkypeWebMedia.mediaAgent.useInsertableStreams.enable === true);
  check('a config without the codec reports nothing', disableAudioWasmCodecs({ a: { b: 1 } }).length === 0);
  const cyclic: any = { a: {} }; cyclic.a.self = cyclic;
  check('a cyclic object terminates', Array.isArray(disableAudioWasmCodecs(cyclic)));
}

// ── 3) The wrapped fetch, end to end ─────────────────────────────────────────────────────────────
{
  const answers = new Map<string, () => Response | Promise<Response>>();
  const calls: { input: unknown; self: unknown }[] = [];
  const logs: string[] = [];
  const win: any = {
    fetch(this: unknown, input: RequestInfo | URL): Promise<Response> {
      calls.push({ input, self: this });
      const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input);
      const a = answers.get(url);
      if (!a) return Promise.reject(new TypeError('Failed to fetch'));
      return Promise.resolve(a());
    },
  };
  const CFG = `${ORIGIN}/config/v1/Skype/1415_1.1.1.1`;
  answers.set(CFG, () => wire(CFG, JSON.stringify(satinConfig()), 200,
    { 'x-ms-test': 'kept', 'content-encoding': 'gzip', 'content-length': '999' }));
  const CLEAN = `${ORIGIN}/config/v1/Teams/clean`;
  const cleanRes = wire(CLEAN, JSON.stringify({ SkypeWebMedia: { audioWasmCodec: { enable: false } } }));
  answers.set(CLEAN, () => cleanRes);
  const MISSING = `${ORIGIN}/config/v1/Skype/missing`;
  const missingRes = wire(MISSING, JSON.stringify(satinConfig()), 404);
  answers.set(MISSING, () => missingRes);
  const HTML = `${ORIGIN}/config/v1/Skype/html`;
  const htmlRes = wire(HTML, '<html>not json</html>');
  answers.set(HTML, () => htmlRes);
  const OTHER = `${ORIGIN}/api/chatsvc/messages`;
  const otherRes = wire(OTHER, JSON.stringify(satinConfig()));
  answers.set(OTHER, () => otherRes);

  check('the guard installs over the page fetch', installTeamsCodecGuard({ target: win, log: (m) => logs.push(m) }) === true);
  check('a second install is a no-op', installTeamsCodecGuard({ target: win }) === false);

  const res: Response = await win.fetch(CFG);
  const body = await res.json();
  check('config response: every audioWasmCodec arrives switched off',
    body.SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable === false
    && body.SkypeWebMedia.mediaAgent.useInsertableStreamsMultiparty.audioWasmCodec.enable === false
    && body.ECS.list[0].audioWasmCodec.enable === false, JSON.stringify(body));
  check('config response: status, url and headers are the original\'s',
    res.status === 200 && res.url === CFG && res.headers.get('x-ms-test') === 'kept'
    && res.headers.get('content-type') === 'application/json', `${res.status} ${res.url}`);
  check('config response: the stale encoding and length are dropped',
    res.headers.get('content-encoding') === null && res.headers.get('content-length') === null);
  check('config response: the rewrite is logged with the codecs it disabled',
    logs.some((l) => l.includes('disabled') && l.includes('SatinFB') && l.includes('MUCHv2')), logs.join(' | '));

  const viaRequest: Response = await win.fetch(new Request(CFG));
  const reqBody = await viaRequest.json();
  check('a Request input is rewritten too',
    reqBody.SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable === false);

  check('a non-config request returns the very same response', (await win.fetch(OTHER)) === otherRes);
  check('a non-config request body is untouched',
    (await otherRes.clone().json()).SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable === true);
  check('a config with nothing to disable returns the very same response', (await win.fetch(CLEAN)) === cleanRes);
  check('a non-200 config returns the very same response', (await win.fetch(MISSING)) === missingRes);
  const htmlBack: Response = await win.fetch(HTML);
  check('a config body that is not JSON falls back to the original response (still readable)',
    htmlBack === htmlRes && (await htmlBack.text()) === '<html>not json</html>');

  let rejected: unknown = null;
  try { await win.fetch(`${ORIGIN}/config/v1/Skype/offline`); } catch (e) { rejected = e; }
  check('a network error on the config path rejects exactly as before',
    rejected instanceof TypeError && (rejected as Error).message === 'Failed to fetch');

  const self = { marker: 1 };
  await win.fetch.call(self, OTHER);
  check('the original fetch runs with the caller\'s this', calls[calls.length - 1].self === self);

  const stats = teamsCodecGuardStats(win);
  check('guard stats count configs seen and rewritten',
    stats.configsSeen === 5 && stats.configsRewritten === 2 && stats.disabled.length === 6, JSON.stringify(stats));
}

// ── 4) A rewrite that fails mid-way hands back the original ──────────────────────────────────────
{
  const res = wire(`${ORIGIN}/config/v1/x`, '{}');
  Object.defineProperty(res, 'clone', { value: () => { throw new Error('boom'); } });
  const out = await rewriteTeamsConfigResponse(res);
  check('a throwing clone yields the original response', out.response === res && out.disabled.length === 0);
}

// ── 5) Reading the inbound codec from getStats() ─────────────────────────────────────────────────
const statsPc = (entries: any[]) => ({
  getReceivers: () => [],
  getStats: async () => new Map(entries.map((e) => [e.id, e])),
});
{
  const opus = statsPc([
    { id: 'IT01A', type: 'inbound-rtp', kind: 'audio', codecId: 'CIT01_111', packetsReceived: 1200, totalSamplesReceived: 960000 },
    { id: 'CIT01_111', type: 'codec', mimeType: 'audio/opus', payloadType: 111, clockRate: 48000 },
    { id: 'IT01V', type: 'inbound-rtp', kind: 'video', codecId: 'CIT01_96', packetsReceived: 50 },
  ]);
  const satin = statsPc([
    { id: 'IT02A', type: 'inbound-rtp', kind: 'audio', codecId: 'CIT02_109', packetsReceived: 800, totalSamplesReceived: 0 },
    { id: 'CIT02_109', type: 'codec', mimeType: 'audio/L16', payloadType: 109, clockRate: 16000 },
  ]);
  const closed = { getStats: async () => { throw new Error('closed'); } };
  const codecs = await readInboundAudioCodecs([opus, satin, closed as any, {} as any]);
  check('inbound audio streams are read with their codec (video ignored, closed pc skipped)',
    codecs.length === 2 && codecs[0].mimeType === 'audio/opus' && codecs[0].payloadType === 111
    && codecs[0].totalSamplesReceived === 960000 && codecs[1].mimeType === 'audio/L16', JSON.stringify(codecs));

  const v = (c: InboundAudioCodec[]) => inboundAudioVerdict(c);
  check('verdict: opus with samples is decoding', v([codecs[0]]) === 'decoding');
  check('verdict: L16 with packets and 0 samples is the proprietary-codec deaf join', v([codecs[1]]) === 'proprietary-codec');
  check('verdict: any stream decoding wins', v(codecs) === 'decoding');
  check('verdict: opus with packets and 0 samples is no-samples',
    v([{ mimeType: 'audio/opus', packetsReceived: 10, totalSamplesReceived: 0 }]) === 'no-samples');
  check('verdict: nothing with packets yet is no-inbound-audio',
    v([]) === 'no-inbound-audio' && v([{ mimeType: 'audio/L16', packetsReceived: 0 }]) === 'no-inbound-audio');
}

// ── 6) The watch: logs once per change, warns on the deaf codec ──────────────────────────────────
{
  const timers: { fn: () => void; ms: number }[] = [];
  const logs: string[] = [];
  const obs: any[] = [];
  let reading: InboundAudioCodec[] = [{ mimeType: 'audio/L16', payloadType: 109, packetsReceived: 400, totalSamplesReceived: 0 }];
  const watch = startInboundCodecWatch({
    log: (m) => logs.push(m),
    onObservation: (o) => obs.push(o),
    read: async () => reading,
    guard: () => ({ configsSeen: 0, configsRewritten: 0, disabled: [] }),
    setTimer: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    clearTimer: () => {},
  });
  check('the watch arms its first readings at 20 s and 60 s', timers.slice(0, 2).map((t) => t.ms).join(',') === '20000,60000');
  await watch.probe();
  check('a deaf L16 reading is logged with a warning and an observation',
    logs.some((l) => l.includes('audio/L16 pt=109') && l.includes('proprietary-codec'))
    && logs.some((l) => l.includes('WARNING')) && obs.length === 1 && obs[0].verdict === 'proprietary-codec', logs.join(' | '));
  check('no config through the guard is said out loud', logs.some((l) => l.includes('no calling config passed the guard')));
  const n = logs.length;
  await watch.probe();
  check('an unchanged reading logs nothing', logs.length === n && obs.length === 1);
  reading = [{ mimeType: 'audio/opus', payloadType: 111, packetsReceived: 900, totalSamplesReceived: 700000 }];
  await watch.probe();
  check('a change to opus is logged as decoding', logs.some((l) => l.includes('audio/opus pt=111') && l.includes('decoding')) && obs.length === 2);
  watch.stop();
}

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ teams-codec-guard: all checks passed');
if (failed) process.exit(1);
