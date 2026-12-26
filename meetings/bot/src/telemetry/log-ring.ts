/**
 * The bot's own recent console lines, kept in memory so a FAILED terminal can carry them out.
 *
 * A bot container is deleted soon after it dies, and the console that explains WHY a join failed
 * goes with it. This is a byte-capped ring over the console, read once when the orchestrator builds
 * a `failed` event; meeting-api keeps the lines at `meeting.data.bot_logs`.
 *
 * On only where the deployment asks (`VEXA_BOT_FAILURE_LOGS`): the lines can name what the page
 * showed and what the bot sent to the chat, so they belong to a meeting's record by choice.
 *
 * Distinct from `telemetry/bot-log.ts`'s `startBotLogSidecar`, which writes a file beside a capture tape.
 * Both tap `console` by wrapping the previous method, so they compose. Restore is LIFO: stop the
 * sidecar first, this second.
 *
 * A log tap must never break the bot: every write is swallowed, and `tail()` cannot throw.
 */
import { redactUrlsIn } from '@vexa/join/url-redaction';
import type { Invocation } from '../config/index.js';

/** Is the failure log on for this bot? */
export function failureLogsEnabled(env: NodeJS.ProcessEnv): boolean {
  return ['1', 'true', 'yes', 'on'].includes((env.VEXA_BOT_FAILURE_LOGS ?? '').trim().toLowerCase());
}

/** Bytes of tail carried on a failure terminal. Mirrors meeting-api's `_BOT_LOGS_BYTE_BUDGET`
 *  (`lifecycle/record.py`) so the wire payload is already inside the budget the sink enforces —
 *  the sink stays the enforcer, this just avoids POSTing megabytes for it to throw away. */
export const BOT_LOG_TAIL_BYTE_BUDGET = 50 * 1024;

export interface BotLogRing {
  /** The kept lines, OLDEST → NEWEST (the order `bot_logs` is read in). Never throws. */
  tail(): string[];
  /** True once the ring has evicted at least one line. */
  truncated(): boolean;
  /** Restore the console methods this ring replaced. Idempotent. */
  stop(): void;
}

/** Every credential a launch carries. The Redis password counts by itself too: a client's error can quote
 *  it without the URL around it. */
export function launchSecrets(inv: Partial<Invocation>): (string | undefined)[] {
  let redisPassword: string | undefined;
  try { redisPassword = decodeURIComponent(new URL(inv.redisUrl ?? '').password); } catch { /* not a URL */ }
  return [inv.passcode, inv.token, inv.call?.token, inv.transcriptionServiceToken,
    inv.s3AccessKey, inv.s3SecretKey, inv.redisUrl, redisPassword, ...stringsIn(inv.source?.grant),
    inv.participantAudio?.url, inv.participantAudio?.secret];
}

/** Every string in a source's grant, at any depth: each source has a shape of its own, and all of it is secret. */
function stringsIn(value: unknown): string[] {
  if (typeof value === 'string') return [value];
  return value !== null && typeof value === 'object' ? Object.values(value).flatMap(stringsIn) : [];
}

/** The ways one secret can stand in a line: as it is, URL-encoded (either hex case, or a form's `+` for a
 *  space), and escaped inside JSON. */
function spellings(secret: string): string[] {
  let encoded = secret;
  try { encoded = encodeURIComponent(secret); } catch { /* half a surrogate pair has no URL spelling */ }
  return [secret, encoded, encoded.replace(/%[0-9A-F]{2}/g, (hex) => hex.toLowerCase()),
    new URLSearchParams({ s: secret }).toString().slice(2), JSON.stringify(secret).slice(1, -1)];
}

/** `user:password@` of a URL of any scheme; redactUrlsIn reads http(s) only. */
const URL_CREDENTIALS = /\b([a-z][a-z0-9+.-]{0,30}:\/\/)[^\s/?#"'<>]*@/gi;

/** One line keeps at most this many characters, cut before it is searched: a page can log a line of any
 *  length, and the search for credentials grows faster than the line. */
const MAX_LINE_CHARS = 8 * 1024;

/** An Error's own fields are not enumerable, so JSON alone would keep `{}`. */
function errorText(e: Error): string {
  const head = `${e.name}: ${e.message}`;
  if (!e.stack) return head;
  return e.stack.startsWith(head) ? e.stack : `${head}\n${e.stack}`;
}

const METHODS = ['log', 'info', 'warn', 'error', 'debug'] as const;

/**
 * Start taping `console` into a byte-capped ring. Returns the ring; call `stop()` at teardown.
 *
 * Lines are `<iso> <LEVEL> <body>` with no trailing newline — meeting-api's trimmer charges one
 * byte per line for the implicit newline, so the two budgets agree.
 */
export function startBotLogRing(
  opts: {
    maxBytes?: number; console?: Partial<Console>; now?: () => number;
    /** The launch's own credentials: any that reaches a line is masked in the kept copy. */
    secrets?: readonly (string | undefined)[];
  } = {},
): BotLogRing {
  const maxBytes = opts.maxBytes ?? BOT_LOG_TAIL_BYTE_BUDGET;
  const target = (opts.console ?? console) as Record<string, (...a: unknown[]) => void>;
  const original: Partial<Record<string, (...a: unknown[]) => void>> = {};
  let lines: string[] = [];
  let bytes = 0;
  let dropped = 0;
  let stopped = false;

  const sizeOf = (line: string): number => Buffer.byteLength(line, 'utf8') + 1; // +1: implicit newline

  // Longest first, so a secret that contains another is masked whole.
  const secrets = [...new Set((opts.secrets ?? [])
    .filter((x): x is string => typeof x === 'string' && x.length >= 4)
    .flatMap(spellings))].sort((a, b) => b.length - a.length);
  const clean = (text: string): string =>
    secrets.reduce((t, secret) => t.split(secret).join('***'), redactUrlsIn(text)).replace(URL_CREDENTIALS, '$1***@');

  /** Cut on both sides of the masking: a secret that the first cut splits is dropped with its tail. */
  const clip = (body: string): string => {
    if (body.length <= MAX_LINE_CHARS) return clean(body);
    const margin = Math.max(256, ...secrets.map((x) => x.length));
    return `${clean(body.slice(0, MAX_LINE_CHARS + margin)).slice(0, MAX_LINE_CHARS)}…`;
  };

  const push = (line: string): void => {
    lines.push(line);
    bytes += sizeOf(line);
    // Evict the OLDEST first — the lines nearest the failure are the ones worth carrying. Always
    // keep at least one line, so a single over-budget line still says something rather than nothing.
    while (bytes > maxBytes && lines.length > 1) {
      bytes -= sizeOf(lines.shift()!);
      dropped++;
    }
  };

  const fmt = (level: string, args: unknown[]): string => {
    const body = args.map((a) => {
      if (typeof a === 'string') return a;
      if (a instanceof Error) return errorText(a);
      try { return JSON.stringify(a, (_key, v) => (v instanceof Error ? errorText(v) : v)); } catch { return String(a); }
    }).join(' ');
    return `${new Date(opts.now?.() ?? Date.now()).toISOString()} ${level} ${clip(body)}`;
  };

  for (const m of METHODS) {
    const prev = target[m];
    if (typeof prev !== 'function') continue;
    original[m] = prev;
    target[m] = (...args: unknown[]): void => {
      try { push(fmt(m.toUpperCase(), args)); } catch { /* a log tap must never break the bot */ }
      prev.apply(target, args);
    };
  }

  return {
    tail: () => lines.slice(),
    truncated: () => dropped > 0,
    stop(): void {
      if (stopped) return;
      stopped = true;
      for (const m of METHODS) if (original[m]) target[m] = original[m]!;
    },
  };
}
