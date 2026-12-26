/**
 * Keep a Teams call on a codec the browser itself decodes.
 *
 * Teams' calling config (`GET …/config/v<N>/…`, JSON) can turn on Microsoft's own audio codecs
 * (SATIN, MUCH) through an `audioWasmCodec` block. The call then offers `audio/L16`, Teams decodes
 * the audio itself and plays it through a stream of its own; the native remote track receives
 * packets and decodes nothing, so capture records silence while speaker hints keep arriving. The
 * guard switches every such block off before Teams reads the config, and the call negotiates Opus.
 *
 * Install at document start, before Teams fetches its config and before the remote-audio hook. Every
 * other request passes untouched, and any failure while rewriting hands Teams the original response.
 *
 * A page whose `window.__vexaTeamsKeepCodecs` is true reads its config as Teams sent it; the guard only counts.
 *
 * The mechanism was reported in Vexa-ai/vexa#2084 (finding credited there to
 * attendee-labs/attendee#1208).
 */

/** Paths of Teams' calling config: `/config/v1/…`, `/config/v2/…`. */
const CONFIG_PATH = /^\/config\/v\d+\//i;
/** The config is a few kB of nesting; the bound keeps a cyclic body harmless. */
const MAX_DEPTH = 40;

/** One codec block the guard switched off: where it sat in the config, and which codec it named. */
export interface DisabledWasmCodec {
  /** Dotted path of the `audioWasmCodec` block, e.g. `SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec`. */
  path: string;
  /** The block's `codec` value where present (`SatinFB`, `MUCHv2`, …). */
  codec?: string;
}

/** Whether `input` (a string, URL or Request, as `fetch` accepts) addresses Teams' calling config. */
export function isTeamsCallingConfigUrl(input: unknown, base?: string): boolean {
  try {
    const raw = typeof Request !== 'undefined' && input instanceof Request ? input.url : String(input);
    const origin = base ?? (typeof location !== 'undefined' ? location.href : undefined);
    return CONFIG_PATH.test(new URL(raw, origin).pathname);
  } catch {
    return false;
  }
}

const enabled = (v: unknown): boolean =>
  v === true || v === 1 || (typeof v === 'string' && v.trim().toLowerCase() === 'true');

/** Switch off, in place, every enabled `audioWasmCodec` block anywhere in `config`; returns the blocks switched off. */
export function disableAudioWasmCodecs(config: unknown): DisabledWasmCodec[] {
  const out: DisabledWasmCodec[] = [];
  const walk = (node: unknown, path: string, depth: number): void => {
    if (!node || typeof node !== 'object' || depth > MAX_DEPTH) return;
    for (const key of Object.keys(node as object)) {
      const child = (node as Record<string, unknown>)[key];
      if (!child || typeof child !== 'object') continue;
      const here = path ? `${path}.${key}` : key;
      const block = child as Record<string, unknown>;
      if (key === 'audioWasmCodec' && enabled(block.enable)) {
        block.enable = false;
        out.push(typeof block.codec === 'string' ? { path: here, codec: block.codec } : { path: here });
      } else {
        walk(child, here, depth + 1);
      }
    }
  };
  walk(config, '', 0);
  return out;
}

/**
 * The response Teams should read: the original when there is nothing to change or anything fails,
 * otherwise a copy (same status, headers and url) with every `audioWasmCodec` switched off.
 */
export async function rewriteTeamsConfigResponse(
  res: Response,
): Promise<{ response: Response; disabled: DisabledWasmCodec[] }> {
  try {
    if (!res || res.status !== 200) return { response: res, disabled: [] };
    const config = JSON.parse(await res.clone().text());
    const disabled = disableAudioWasmCodecs(config);
    if (!disabled.length) return { response: res, disabled };
    const headers = new Headers(res.headers);
    // The body below is plain, re-serialized JSON: the original's encoding and length no longer describe it.
    headers.delete('content-encoding');
    headers.delete('content-length');
    const response = new Response(JSON.stringify(config), { status: res.status, statusText: res.statusText, headers });
    Object.defineProperty(response, 'url', { value: res.url });
    Object.defineProperty(response, 'redirected', { value: res.redirected });
    return { response, disabled };
  } catch {
    return { response: res, disabled: [] };
  }
}

/** What the guard has seen on this page. */
export interface TeamsCodecGuardStats {
  /** Calling-config responses that reached the guard. */
  configsSeen: number;
  /** Of those, the ones it rewrote. */
  configsRewritten: number;
  /** Every block it switched off, in order. */
  disabled: DisabledWasmCodec[];
}

export interface TeamsCodecGuardOptions {
  log?: (msg: string) => void;
  /** The window whose `fetch` to wrap. Default: the global window. */
  target?: { fetch?: typeof fetch } & Record<string, any>;
}

/** The guard's counters on `target`; zeros where it never installed. */
export function teamsCodecGuardStats(target: Record<string, any> = globalThis as any): TeamsCodecGuardStats {
  return target.__vexaTeamsCodecGuardStats ?? { configsSeen: 0, configsRewritten: 0, disabled: [] };
}

/** Wrap `fetch` once. True when installed now; false when already installed or the page has no fetch. */
export function installTeamsCodecGuard(opts: TeamsCodecGuardOptions = {}): boolean {
  const win = opts.target ?? (globalThis as any);
  const log = (m: string): void => { try { (opts.log || win.logBot || (() => {}))(m); } catch { /* ignore */ } };
  if (win.__vexaTeamsCodecGuard || typeof win.fetch !== 'function') return false;
  win.__vexaTeamsCodecGuard = true;
  const stats: TeamsCodecGuardStats = { configsSeen: 0, configsRewritten: 0, disabled: [] };
  win.__vexaTeamsCodecGuardStats = stats;

  const original: typeof fetch = win.fetch;
  const guarded = function fetch(this: unknown, input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const pending = original.apply(this, arguments as unknown as [RequestInfo | URL, RequestInit?]);
    if (!isTeamsCallingConfigUrl(input) || !pending || typeof (pending as any).then !== 'function') return pending;
    return pending.then(async (res) => {
      if (win.__vexaTeamsKeepCodecs === true) { stats.configsSeen++; return res; }
      const { response, disabled } = await rewriteTeamsConfigResponse(res);
      stats.configsSeen++;
      if (disabled.length) {
        stats.configsRewritten++;
        stats.disabled.push(...disabled);
        let where = '';
        try { where = new URL(res.url).pathname; } catch { /* keep it short */ }
        log(`[TeamsCodec] calling config ${where}: disabled ${disabled
          .map((d) => `${d.path}${d.codec ? ` (${d.codec})` : ''}`).join(', ')} — the call stays on Opus`);
      }
      return response;
    });
  };
  win.fetch = guarded;
  log('[TeamsCodec] guard installed — calling configs will not enable a proprietary audio codec');
  return true;
}
