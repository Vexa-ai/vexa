// Print a sign-in link for this dashboard, for an instance with no mail relay and no OAuth provider:
//
//   node signin-link.mjs [email]        (default: self-host@vexa.ai)
//
// The link has the form of the mailed one and works once, for 15 minutes. No browser asked for it, so it
// works in any. The account is created at admin-api when it does not exist yet, so the link also works
// where registrations are closed. Whoever runs this already holds the instance's admin key.
import { pathToFileURL } from "node:url";
import { MIN_SECRET_BYTES, mintLinkToken } from "../src/lib/sign-in-link/mint.mjs";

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
  const token = mintLinkToken(email, "operator", env);
  if (!token) throw new Error(`JWT_SECRET must be set to at least ${MIN_SECRET_BYTES} bytes`);
  if (!env.VEXA_ADMIN_API_URL || !env.VEXA_ADMIN_API_KEY) {
    throw new Error("VEXA_ADMIN_API_URL and VEXA_ADMIN_API_KEY must be set");
  }
  const base = (env.NEXT_PUBLIC_APP_URL || env.NEXTAUTH_URL || "http://localhost:3001").replace(/\/+$/, "");
  await ensureUser(email, { url: env.VEXA_ADMIN_API_URL.replace(/\/+$/, ""), key: env.VEXA_ADMIN_API_KEY, fetch });
  return `${base}/auth/verify?token=${encodeURIComponent(token)}`;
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
