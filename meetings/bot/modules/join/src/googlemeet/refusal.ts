/**
 * Google Meet refusing the knock itself — "You can't join this video call".
 *
 * Reproduced on the join harness (29 Oct 2026), seen in production and in a self-hosted
 * log: Meet answers one of two calls with HTTP 403 (gRPC PERMISSION_DENIED,
 * "The caller does not have permission"):
 *   - `MeetingSpaceService/ResolveMeetingSpace`, ~3.5 s after the lobby loads, before any click;
 *   - `MeetingDeviceService/CreateMeetingDevice`, right after "Ask to join" / "Join now".
 * Either way no meeting device exists, so the host never receives a request; the page throws
 * `DisconnectedError, EndCause = 72, StartupCode = 200` and shows "You can't join this video call"
 * with a "Return to home screen" button, then redirects to workspace.google.com after 60 s.
 * (ResolveMeetingSpace answering 404 is a meeting code that does not exist: not this.)
 *
 * Before this module the bot read that screen's button as the waiting room (#471), reported
 * `awaiting_admission`, and polled a page with nothing behind it for its whole lobby budget.
 *
 * The 403 is FLAKY on Google's side, not deterministic: on the harness (our own Meet rooms,
 * 29 Oct 16:18-16:52Z) 9 of 22 knocks that reached the click were refused, and every refused bot got
 * through on its second or third knock (same room, same browser). In prod (31 Oct-1 Nov) refusals came
 * in runs: three knocks seconds apart were all refused, while a fresh bot a minute later got in. So the
 * bot re-knocks a bounded number of times with growing waits and a fresh guest state, and when Meet
 * keeps refusing it fails with a typed `denial` whose message names the refusal — never a lobby wait,
 * never "nobody admitted the bot".
 */
import { Page } from "playwright";
import { log, joinPolicy } from "../_host";
import type { GoogleMeetJoinPolicy } from "../policy";
import { AdmissionError, PLATFORM_RESPONSE_MAX_CHARS, type PlatformResponse } from "../shared/admission";
import { googleJoinRefusedIndicators } from "./selectors";

/** Reason code at the head of every refusal message; join evidence reads it as a platform refusal. */
export const GOOGLE_JOIN_REFUSED = "google_meet_join_refused";

export interface GoogleKnockConfig {
  maxKnocks: number;
  /** Extra wait before knocks 2..n; the last value repeats. Empty = no extra wait. */
  backoffMs: readonly number[];
  /** Wipe the anonymous guest's Google cookies and storage before a re-knock. */
  wipe: boolean;
  /** Requests a host may see per join: above 1, ask again after Meet ends an unanswered one. */
  maxRequests: number;
}

/**
 * This launch's knock settings: join_policy `google_meet.maxKnocks`, `reknockBackoffMs`,
 * `reknockWipe` (policy.ts holds their defaults and bounds). Meet's refusal is independent per knock
 * (join matrix, 2 Nov 2026: ~48% of knocks refused on the test host, ~64% in prod, no difference by node,
 * egress IP, image or fresh browser), so the knock count is the lever: at 64%, 3 knocks fail 26% and
 * 10 knocks fail ~1%. The default adds no wait between knocks: the re-knock itself (navigate, fill,
 * click) takes ~11 s, and longer waits plus the wipe did worse in that matrix (13 of 20 in vs 15 of 20).
 */
export function googleKnockConfig(policy: GoogleMeetJoinPolicy = joinPolicy().google_meet): GoogleKnockConfig {
  return { maxKnocks: policy.maxKnocks, backoffMs: policy.reknockBackoffMs, wipe: policy.reknockWipe, maxRequests: policy.maxRequests };
}

/** The origins whose cookies and storage make up an anonymous guest's Google identity. */
const GOOGLE_ORIGINS = ["https://meet.google.com", "https://accounts.google.com", "https://www.google.com"];

/**
 * Drop the anonymous guest's Google state before a re-knock, so the next knock reaches Meet as a new
 * guest would: the context's cookies, plus every storage kind of the Google origins (Chromium, via CDP).
 * Never called for a signed-in bot, whose persistent profile is its identity. Best effort: a wipe that
 * fails leaves the knock as it was before this change, so it is logged, never thrown.
 */
export async function freshenGoogleGuestState(page: Page): Promise<void> {
  try {
    await page.context().clearCookies();
  } catch (e) {
    log(`⚠️ could not clear cookies before the re-knock: ${(e as Error)?.message ?? e}`);
  }
  try {
    const cdp = await page.context().newCDPSession(page);
    for (const origin of GOOGLE_ORIGINS) {
      await cdp.send("Storage.clearDataForOrigin", { origin, storageTypes: "all" }).catch(() => {});
    }
    await cdp.detach().catch(() => {});
  } catch (e) {
    log(`⚠️ could not clear Google site storage before the re-knock: ${(e as Error)?.message ?? e}`);
  }
}

export interface KnockOptions {
  /** Wipe the guest's Google state between knocks (anonymous bots only). */
  freshen?: boolean;
  /** Waits before knocks 2..n (default: the policy's reknockBackoffMs). */
  backoffMs?: readonly number[];
  /** Knocks per join, the first included (default: the policy's maxKnocks). */
  maxKnocks?: number;
  /** Requests per join that may reach the host, the first included (default: the policy's maxRequests). */
  maxRequests?: number;
  /** Injected for tests. */
  sleep?: (ms: number) => Promise<void>;
  freshenState?: (page: Page) => Promise<void>;
}

const sleepFor = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

// The two calls whose 403 is Meet refusing this join. Group 1 names the call in the evidence.
const REFUSING_RPC = /(MeetingSpaceService\/ResolveMeetingSpace|MeetingDeviceService\/CreateMeetingDevice)/;

// Per page: the refused call of the CURRENT knock ("<call> answered HTTP 403"), and whether the
// response listener is already attached. WeakMap/WeakSet so nothing outlives the page.
const refusedCall = new WeakMap<object, string>();
// Per page: what the refusing call answered (call, status, body), for the evidence.
const refusedAnswer = new WeakMap<object, PlatformResponse>();
const bodyRead = new WeakMap<object, Promise<void>>();
// Per page: the lobby button this knock found (a selector key, never page text).
const lobbyCta = new WeakMap<object, NonNullable<PlatformResponse["cta"]>>();

/** The selector key of a lobby button the join flow matched: which offer the room made. */
export function ctaKeyOf(selector: string): NonNullable<PlatformResponse["cta"]> {
  if (/Ask to join/.test(selector)) return "ask_to_join";
  if (/Switch here/.test(selector)) return "switch_here";
  if (/Join now|has-text\("Join"\)/.test(selector)) return "join_now";
  return "other";
}

/** The join flow found the lobby's button (call right after waitForLobbyCta returns). */
export function noteLobbyCta(page: Page, selector: string): void {
  try { lobbyCta.set(page as unknown as object, ctaKeyOf(selector)); } catch { /* never breaks a join */ }
}

/** Meet's 403 message when the meeting itself does not admit a guest from a browser (its owner allows
 *  only its own app). The flaky refusal says only "The caller does not have permission". Every knock gets
 *  the same answer, so the bot does not knock again, and the message leaves out GOOGLE_JOIN_REFUSED so
 *  meeting-api starts no new pod either. */
export const GOOGLE_GUEST_BLOCKED = "cannot resolve this meeting due to the client";

const cap = (s: string) => s.slice(0, PLATFORM_RESPONSE_MAX_CHARS);
const watched = new WeakSet<object>();

/**
 * Listen for Meet refusing the join. Idempotent per page; call it before navigating to the meeting
 * (ResolveMeetingSpace answers during the lobby load). The network answer is the primary signal: it does not depend on the UI language and
 * it outlives the refusal screen (which Meet replaces with a redirect after 60 s).
 */
export function watchGoogleJoinRefusal(page: Page): void {
  const key = page as unknown as object;
  if (watched.has(key) || typeof (page as any).on !== "function") return;
  watched.add(key);
  page.on("response", (response) => {
    try {
      const call = response.status() === 403 ? REFUSING_RPC.exec(response.url())?.[1] : undefined;
      if (call) {
        const what = `${call.split("/")[1]} answered HTTP 403`;
        refusedCall.set(key, what);
        log(`🚫 Google Meet refused the join: ${what}`);
        const answer: PlatformResponse = { call: call.split("/")[1], status: 403 };
        refusedAnswer.set(key, answer);
        bodyRead.set(key, Promise.resolve().then(() => response.text())
          .then((t) => { if (typeof t === "string" && t) answer.body = cap(t); })
          .catch(() => { /* a body we cannot read is simply absent */ }));
      }
    } catch { /* a response we cannot read is not evidence */ }
  });
}

/** Forget the previous knock's refusal before knocking again on the same page. */
export function resetGoogleJoinRefusal(page: Page): void {
  refusedCall.delete(page as unknown as object);
  refusedAnswer.delete(page as unknown as object);
  bodyRead.delete(page as unknown as object);
  lobbyCta.delete(page as unknown as object);
}

/** What Meet returned for the current knock's refusal: the refusing answer and the refusal element's text. */
export async function googleJoinRefusalResponse(page: Page): Promise<PlatformResponse | undefined> {
  const key = page as unknown as object;
  // the body is read off the network answer; wait for it briefly, never past 2 s
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([bodyRead.get(key) ?? Promise.resolve(), new Promise((r) => { timer = setTimeout(r, 2000); })]);
  if (timer) clearTimeout(timer);
  const out: PlatformResponse = { ...(refusedAnswer.get(key) ?? {}) };
  const cta = lobbyCta.get(key);
  out.refused_at = cta ? "after_cta" : "before_cta";
  out.cta = cta ?? "none";
  for (const selector of googleJoinRefusedIndicators) {
    const el = page.locator(selector).first();
    if (await el.isVisible().catch(() => false)) {
      const t = await el.innerText({ timeout: 500 }).catch(() => "");
      if (t && t.trim()) out.page_text = cap(t.trim());
      break;
    }
  }
  return Object.keys(out).length ? out : undefined;
}

/** What shows Meet refused this knock, or null. Either signal alone is enough. */
export async function checkForGoogleJoinRefused(page: Page): Promise<string | null> {
  const evidence: string[] = [];
  const call = refusedCall.get(page as unknown as object);
  if (call) evidence.push(call);
  for (const selector of googleJoinRefusedIndicators) {
    const visible = await page.locator(selector).first().isVisible().catch(() => false);
    if (visible) {
      evidence.push(`Meet showed "You can't join this video call"`);
      break;
    }
  }
  return evidence.length ? evidence.join("; ") : null;
}

/** One refused knock. A typed `denial`: Meet said no, and no host was ever asked. */
export class GoogleJoinRefusedError extends AdmissionError {
  readonly evidence: string;
  /** The meeting does not admit a guest from a browser (GOOGLE_GUEST_BLOCKED): no knock can pass. */
  readonly guestBlocked: boolean;
  constructor(evidence: string, knocks = 1, guestBlocked = false) {
    super(
      "denial",
      guestBlocked
        ? `Google Meet refused the join: this meeting does not admit guests joining from a browser ` +
          `(${evidence}: Meet says the requester ${GOOGLE_GUEST_BLOCKED}); the host never received a request to admit the bot`
        : `${GOOGLE_JOIN_REFUSED}: Google Meet refused the join on ${knocks} of ${knocks} knock${knocks === 1 ? "" : "s"} (${evidence}); ` +
        `the host never received a request to admit the bot`,
    );
    this.name = "GoogleJoinRefusedError";
    this.evidence = evidence;
    this.guestBlocked = guestBlocked;
  }
}

export async function throwIfGoogleJoinRefused(page: Page, context: string): Promise<void> {
  const evidence = await checkForGoogleJoinRefused(page);
  if (evidence) {
    log(`🚫 Google Meet refused the join (${evidence}, ${context})`);
    const answer = await googleJoinRefusalResponse(page).catch(() => undefined);
    const err = new GoogleJoinRefusedError(evidence, 1, !!answer?.body?.includes(GOOGLE_GUEST_BLOCKED));
    err.platformResponse = answer;
    throw err;
  }
}

/**
 * Meet ended a request the host never answered: "No one responded to your request to join the call",
 * or the redirect off Meet that follows it (admission.ts). Meet does so after about 10 minutes, on its
 * clock, not on the lobby budget. The message keeps the words join evidence reads as Meet's own expiry.
 */
export class GoogleKnockExpiredError extends AdmissionError {
  constructor(why: string) {
    super("lobby_timeout", `Google Meet ended the join request, nobody admitted the bot: ${why}`);
    this.name = "GoogleKnockExpiredError";
  }
}

/** A new request is made only with at least this much of the lobby budget left. */
const REQUEST_MIN_BUDGET_MS = 60_000;
/** … and only after Meet kept the ended request open this long: one it ends sooner is not its
 *  10-minute expiry, and asking again on it could loop. */
const REQUEST_MIN_OPEN_MS = 120_000;

/**
 * Run one knock (`knock` = join click + admission wait) and knock again while Meet refuses it, up to
 * join_policy maxKnocks, waiting reknockBackoffMs before each re-knock and, for an
 * anonymous bot, starting it from a fresh Google state. When Meet ends a request nobody answered and
 * join_policy maxRequests allows more than one, ask again while the budget has room. Any other
 * outcome — admitted, denied by the host, our own lobby timeout, a crash — ends the loop as it is. `knock` receives the lobby budget still
 * left, so neither the waits nor the re-knocks extend the wait the control plane issued.
 */
export async function knockUntilGoogleAccepts(
  page: Page,
  timeoutMs: number,
  knock: (remainingMs: number) => Promise<boolean>,
  now: () => number = Date.now,
  opts: KnockOptions = {},
): Promise<boolean> {
  const sleep = opts.sleep ?? sleepFor;
  const freshenState = opts.freshenState ?? freshenGoogleGuestState;
  const deadline = now() + timeoutMs;
  let attempt = 0;                                    // knocks Meet refused
  let requests = 0;                                   // requests Meet ended unanswered
  let expired: GoogleKnockExpiredError | undefined;   // the last of them
  for (;;) {
    resetGoogleJoinRefusal(page);
    const knockedAt = now();
    try {
      return await knock(Math.max(deadline - knockedAt, 0));
    } catch (e) {
      if (e instanceof GoogleKnockExpiredError) {
        expired = e;
        requests++;
        const maxRequests = opts.maxRequests ?? googleKnockConfig().maxRequests;
        const left = deadline - now();
        if (requests >= maxRequests || left < REQUEST_MIN_BUDGET_MS || now() - knockedAt < REQUEST_MIN_OPEN_MS) throw e;
        log(`🔁 Google Meet ended join request ${requests} of ${maxRequests} unanswered; asking again with ${Math.round(left / 1000)} s of the lobby budget left`);
        continue;
      }
      if (!(e instanceof GoogleJoinRefusedError)) throw e;
      attempt++;
      const backoff = opts.backoffMs ?? googleKnockConfig().backoffMs;
      const wait = backoff.length ? backoff[Math.min(attempt - 1, backoff.length - 1)] : 0;
      const maxKnocks = opts.maxKnocks ?? googleKnockConfig().maxKnocks;
      // A wait that would use up the budget leaves no time to knock, and a meeting that does not admit
      // browser guests refuses every knock: report the refusal now.
      if (e.guestBlocked || attempt >= maxKnocks || deadline - now() <= wait) {
        // The host already saw a request and let it expire: that, not the refusal, is the verdict.
        if (expired) throw expired;
        const last = new GoogleJoinRefusedError(e.evidence, attempt, e.guestBlocked);
        last.platformResponse = e.platformResponse;   // the last knock's answer, as Meet gave it
        throw last;
      }
      log(`🔁 Google Meet refused knock ${attempt} of ${maxKnocks} (${e.evidence}); knocking again${wait ? ` in ${Math.round(wait / 1000)} s` : ""}${opts.freshen ? " as a fresh guest" : ""}`);
      if (wait > 0) await sleep(wait);
      if (opts.freshen) await freshenState(page);
    }
  }
}
