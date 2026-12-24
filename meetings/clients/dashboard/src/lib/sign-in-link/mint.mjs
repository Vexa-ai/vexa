/**
 * Making a sign-in link's token, for the mailed link and for the one an operator prints.
 *
 * Plain JavaScript, because `scripts/signin-link.mjs` runs outside Next.js and reads this same file.
 *
 *   <payload>.<signature>
 *   payload   = base64url of {e: address, x: expiry in seconds, j: the link's own id, b: browser[, o: 1]}
 *   signature = base64url of HMAC-SHA256(link key, payload)
 *
 * `b` is the SHA-256 of the value the asking browser holds in a cookie (`token.ts`). A link the
 * operator prints was asked for in no browser: `b` is empty and `o` says so.
 */
import { createHmac, randomUUID } from "node:crypto";

/** How long a link works. */
export const LINK_SECONDS = 15 * 60;

/** The shortest JWT_SECRET that signs anything, in bytes. */
export const MIN_SECRET_BYTES = 32;

/** JWT_SECRET, or null when it is missing or too short to sign with.
 *  @param {Record<string, string | undefined>} env @returns {string | null} */
export function signingSecret(env) {
  const secret = (env.JWT_SECRET || "").trim();
  return Buffer.byteLength(secret, "utf8") < MIN_SECRET_BYTES ? null : secret;
}

/** The key links are signed with. It is made from JWT_SECRET, so that a link and an admin session,
 *  which JWT_SECRET signs itself, never share a key.
 *  @param {Record<string, string | undefined>} env @returns {string | null} */
export function linkKey(env) {
  const secret = signingSecret(env);
  return secret && createHmac("sha256", secret).update("vexa-dashboard/sign-in-link/v1").digest("hex");
}

/** @param {string} payload @param {string} key @returns {string} */
export function sign(payload, key) {
  return createHmac("sha256", key).update(payload).digest("base64url");
}

/** A token for `email`, or null without a usable JWT_SECRET. `browser` is the claim of the browser
 *  that asked; "operator" makes the link that works in any browser.
 *  @param {string} email
 *  @param {{ claim: string } | "operator"} browser
 *  @param {Record<string, string | undefined>} env
 *  @param {number} [now] milliseconds
 *  @returns {string | null} */
export function mintLinkToken(email, browser, env, now = Date.now()) {
  const key = linkKey(env);
  if (!key) return null;
  const claims = { e: email, x: Math.floor(now / 1000) + LINK_SECONDS, j: randomUUID() };
  const bound = browser === "operator" ? { b: "", o: 1 } : { b: browser.claim };
  const payload = Buffer.from(JSON.stringify({ ...claims, ...bound })).toString("base64url");
  return `${payload}.${sign(payload, key)}`;
}
