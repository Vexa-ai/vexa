/**
 * Before a launch loads a bundle, it asks meeting-api what to run now (POST /bots/internal/hot/launch, with the
 * same MeetingToken as its lifecycle events). The configuration in its environment was made at spawn: a bot that
 * waited for capacity may hold expired links, and a bundle stopped since then must not run.
 *
 * meeting-api answers the run recorded at spawn as the rollout in force resolves it now (that run with fresh links,
 * the default's when it was stopped, or nothing). Only the bundles of that answer run. No answer in time, an error or
 * a malformed answer: the image's own code runs. The values already applied from the environment stay as they are:
 * the lanes read them when their modules loaded.
 *
 * A changed answer's joinPolicy goes through the same check as the environment's (hot/env.ts readJoinPolicy):
 * whichever source a value comes from, the bot drops what its own join bounds do not accept.
 *
 * Never throws.
 */
import { bundleOf, type HotBundleSpec, type HotLaunch } from './env.js';
import { readJoinPolicy, type JoinPolicyBound } from './join-policy.js';
import type { HotValues } from './types.js';

export type ConfirmStatus = 'same' | 'changed' | 'unanswered';

export interface ConfirmedLaunch {
  /** the run recorded at spawn ('same'), another one ('changed'), or no answer: the image's code ('unanswered') */
  status: ConfirmStatus;
  join?: HotBundleSpec;
  capture?: HotBundleSpec;
  joinPolicy?: HotValues;
  detail?: string;
  /** the answered joinPolicy fields the bot dropped, as hot-env names them */
  problems?: string[];
}

export type ConfirmFetch = (url: string, init: {
  method: string; headers: Record<string, string>; body: string; signal: AbortSignal; redirect: 'error';
}) => Promise<{ ok: boolean; status: number; json(): Promise<unknown> }>;

export interface ConfirmOptions {
  /** invocation.v1 `meetingApiCallbackUrl` */
  callbackUrl?: string;
  /** invocation.v1 `token`, this session's MeetingToken */
  token?: string;
  /** invocation.v1 `connectionId` */
  connectionId?: string;
  fetchImpl?: ConfirmFetch;
  timeoutMs?: number;
  /** the join bounds table; defaults to the baked @vexa/join's */
  joinBounds?: () => Record<string, Record<string, JoinPolicyBound>>;
}

export const CONFIRM_TIMEOUT_MS = 3_000;
const CALLBACK_PATH = '/bots/internal/callback/lifecycle';
const CONFIRM_PATH = '/bots/internal/hot/launch';

/** The confirm URL beside the lifecycle callback, or null when the callback URL does not end in its path. */
export function confirmUrl(callbackUrl: string | undefined): string | null {
  if (!callbackUrl) return null;
  let u: URL;
  try { u = new URL(callbackUrl); } catch { return null; }
  if (!u.pathname.endsWith(CALLBACK_PATH)) return null;
  u.pathname = u.pathname.slice(0, -CALLBACK_PATH.length) + CONFIRM_PATH;
  u.search = '';
  return u.toString();
}

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

/** What this launch runs: `launch` (from the environment) as meeting-api confirms it now. */
export async function confirmHotLaunch(launch: HotLaunch, opts: ConfirmOptions): Promise<ConfirmedLaunch> {
  const unanswered = (detail: string): ConfirmedLaunch => ({ status: 'unanswered', joinPolicy: launch.joinPolicy, detail: detail.slice(0, 300) });
  const url = confirmUrl(opts.callbackUrl);
  if (!url || !opts.connectionId) return unanswered('no meeting-api to ask');
  const headers: Record<string, string> = { 'content-type': 'application/json' };
  if (opts.token) headers.authorization = `Bearer ${opts.token}`;
  // a timer of its own, not AbortSignal.timeout: that one does not keep the process waiting for it
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(new Error(`no answer in ${opts.timeoutMs ?? CONFIRM_TIMEOUT_MS} ms`)),
    opts.timeoutMs ?? CONFIRM_TIMEOUT_MS);
  try {
    const res = await (opts.fetchImpl ?? (globalThis.fetch as unknown as ConfirmFetch))(url, {
      method: 'POST', headers, body: JSON.stringify({ connection_id: opts.connectionId }),
      signal: abort.signal, redirect: 'error',
    });
    if (!res.ok) return unanswered(`HTTP ${res.status}`);
    const body = await res.json();
    if (!isObject(body) || typeof body.same !== 'boolean' || !isObject(body.launch) || body.launch.schema !== 'bot-hot.v1') {
      return unanswered('not an answer');
    }
    const problems: string[] = [];
    const join = bundleOf(body.launch.join, 'join', problems);
    const capture = bundleOf(body.launch.capture, 'capture', problems);
    if (problems.length) return unanswered(problems.join('; '));
    if (body.same) return { status: 'same', join, capture, joinPolicy: launch.joinPolicy };
    const dropped: string[] = [];
    const joinPolicy = readJoinPolicy(body.launch.joinPolicy, 'confirm.joinPolicy', dropped, opts.joinBounds);
    return { status: 'changed', join, capture, joinPolicy, ...(dropped.length ? { problems: dropped } : {}) };
  } catch (e) {
    return unanswered((e as Error)?.message ?? String(e));
  } finally {
    clearTimeout(timer);
  }
}
