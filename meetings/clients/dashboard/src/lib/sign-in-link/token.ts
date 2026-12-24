/**
 * Checking a sign-in link: made here, not expired, opened in the browser that asked for it, and
 * not used before. The token's form is described in `mint.mjs`.
 */
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { withBasePath } from "@/lib/base-path";
import { redeemSigninLink } from "@/lib/vexa-admin-api";
import { LINK_SECONDS, linkKey, mintLinkToken, sign } from "./mint.mjs";

/** The cookie that ties a link to the browser that asked for it. The verify route checks it, and the route that
 *  mails a link reads it, so that a browser keeps one value for all its links. */
export const BROWSER_COOKIE = "vexa-signin-bind";
const BROWSER_VALUE = /^[A-Za-z0-9_-]{43}$/;

export function browserCookieOptions(secure: boolean) {
  return {
    httpOnly: true,
    secure,
    sameSite: "lax" as const,
    path: withBasePath("/api/auth"),
    // Longer than a link, so that an old link is called expired and not another browser's.
    maxAge: 60 * 60,
  };
}

/** The value this browser already holds, so that every link it asked for stays good, or a new one. */
export function browserValue(cookie: string | undefined): string {
  return cookie && BROWSER_VALUE.test(cookie) ? cookie : randomBytes(32).toString("base64url");
}

/** What the link carries for a browser: a hash, so that the mail never holds the cookie. */
function claimOf(browser: string): string {
  return createHash("sha256").update(browser, "utf8").digest("base64url");
}

function same(a: string, b: string): boolean {
  const [x, y] = [Buffer.from(a, "utf8"), Buffer.from(b, "utf8")];
  return x.length === y.length && timingSafeEqual(x, y);
}

/** A link's token for `email`, good only in the browser that holds `browser`. Null: no usable secret. */
export function mintForBrowser(email: string, browser: string, now?: number): string | null {
  return mintLinkToken(email, { claim: claimOf(browser) }, process.env, now);
}

export type LinkRefusal = "not-configured" | "invalid" | "expired" | "other-browser" | "used" | "unavailable";
export type LinkCheck =
  | { ok: true; email: string; id: string; expiresAt: number }
  | { ok: false; reason: LinkRefusal };

/** Everything the token itself can say. It does not use the link up. */
export function readLink(token: string, cookie: string | undefined, now = Date.now()): LinkCheck {
  const refuse = (reason: LinkRefusal): LinkCheck => ({ ok: false, reason });
  const key = linkKey(process.env);
  if (!key) return refuse("not-configured");

  const [payload, signature, ...rest] = token.split(".");
  if (!payload || !signature || rest.length || !same(signature, sign(payload, key))) return refuse("invalid");

  let claims: { e?: unknown; x?: unknown; j?: unknown; b?: unknown; o?: unknown };
  try {
    claims = JSON.parse(Buffer.from(payload, "base64url").toString("utf8"));
  } catch {
    return refuse("invalid");
  }
  const { e: email, x: expiresAt, j: id, b: claim } = claims;
  if (typeof email !== "string" || !email || typeof id !== "string" || !id) return refuse("invalid");
  if (typeof expiresAt !== "number" || typeof claim !== "string") return refuse("invalid");
  // Every link names its browser, but for the operator's, which says that it names none.
  if (!claim !== (claims.o === 1)) return refuse("invalid");

  const seconds = Math.floor(now / 1000);
  if (seconds >= expiresAt) return refuse("expired");
  if (expiresAt - seconds > LINK_SECONDS) return refuse("invalid");
  if (claim && !(cookie && BROWSER_VALUE.test(cookie) && same(claim, claimOf(cookie)))) return refuse("other-browser");

  return { ok: true, email, id, expiresAt };
}

/**
 * Check a link and use it up: the only way to a sign-in. admin-api keeps the record of used links,
 * one for all replicas. When it cannot answer, the link is refused and stays unused.
 */
export async function spendLink(token: string, cookie: string | undefined, now?: number): Promise<LinkCheck> {
  const link = readLink(token, cookie, now);
  if (!link.ok) return link;
  const answer = await redeemSigninLink(link.id, link.expiresAt);
  if (answer.success && answer.data?.first === true) return link;
  return { ok: false, reason: answer.error?.code === "CONFLICT" ? "used" : "unavailable" };
}
