/**
 * A Teams calling config never switches the call to a codec the browser cannot decode, and nothing
 * else the page fetches changes.
 *
 * No browser, no meeting: Node's own fetch types (Response, Request, Headers) stand in for the
 * page's, and the fetch being wrapped is a stub that answers from a table.
 */
import {
  installTeamsCodecGuard, teamsCodecGuardStats, isTeamsCallingConfigUrl, disableAudioWasmCodecs,
  rewriteTeamsConfigResponse,
} from '../codec-guard.js';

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

  win.__vexaTeamsKeepCodecs = true;
  const kept = await (await win.fetch(CFG)).json();
  check('a page that keeps its codecs reads the config as sent, and it is counted',
    kept.SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable === true
      && stats.configsSeen === 6 && stats.configsRewritten === 2, JSON.stringify(stats));
}

// ── 4) A rewrite that fails mid-way hands back the original ──────────────────────────────────────
{
  const res = wire(`${ORIGIN}/config/v1/x`, '{}');
  Object.defineProperty(res, 'clone', { value: () => { throw new Error('boom'); } });
  const out = await rewriteTeamsConfigResponse(res);
  check('a throwing clone yields the original response', out.response === res && out.disabled.length === 0);
}

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ teams-codec-guard: all checks passed');
if (failed) process.exit(1);
