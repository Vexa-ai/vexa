// Print a sign-in link for this dashboard, for an instance with no mail relay and no OAuth provider:
//
//   node signin-link.mjs [email]        (default: self-host@vexa.ai)
//
// The link is the emailed one: the token /auth/verify accepts, signed with JWT_SECRET, valid for 15
// minutes. The account is created at admin-api when it does not exist yet, so the link also works
// where registrations are closed. Whoever runs this already holds the instance's admin key.
import { createHmac } from "node:crypto";
import { pathToFileURL } from "node:url";

const LIFETIME_S = 15 * 60;

const part = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");

/** The HS256 token src/app/api/auth/verify/route.ts verifies. */
export function linkToken(email, secret, now = Math.floor(Date.now() / 1000)) {
  const body = `${part({ alg: "HS256", typ: "JWT" })}.${part({ email, type: "magic-link", iat: now, exp: now + LIFETIME_S })}`;
  return `${body}.${createHmac("sha256", secret).update(body).digest("base64url")}`;
}

/** POST /admin/users answers the existing account, or creates it. */
export async function ensureUser(email, { url, key, fetch = globalThis.fetch }) {
  const answer = await fetch(`${url}/admin/users`, {
    method: "POST",
    headers: { "X-Admin-API-Key": key, "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  });
  if (!answer.ok) throw new Error(`admin-api answered ${answer.status}`);
}

export async function signinLink(email, env, fetch = globalThis.fetch) {
  const secret = (env.JWT_SECRET || "").trim();
  if (secret.length < 32) throw new Error("JWT_SECRET must be set to at least 32 characters");
  if (!env.VEXA_ADMIN_API_URL || !env.VEXA_ADMIN_API_KEY) {
    throw new Error("VEXA_ADMIN_API_URL and VEXA_ADMIN_API_KEY must be set");
  }
  const base = (env.NEXT_PUBLIC_APP_URL || env.NEXTAUTH_URL || "http://localhost:3001").replace(/\/+$/, "");
  await ensureUser(email, { url: env.VEXA_ADMIN_API_URL.replace(/\/+$/, ""), key: env.VEXA_ADMIN_API_KEY, fetch });
  return `${base}/auth/verify?token=${encodeURIComponent(linkToken(email, secret))}`;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const email = (process.argv[2] || "self-host@vexa.ai").trim().toLowerCase();
  signinLink(email, process.env).then(
    (link) => console.log(link),
    (error) => {
      console.error(`signin-link: ${error.message}`);
      process.exitCode = 1;
    },
  );
}
