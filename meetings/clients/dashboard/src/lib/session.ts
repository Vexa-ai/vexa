// Asks the gateway whose a session token is.
export type SessionUser = {
  /** Numeric user id, as a string. */
  id: string;
  email: string;
};

export type SessionCheck =
  | { status: "valid"; user: SessionUser }
  | { status: "invalid" }
  | { status: "unavailable" };

/**
 * Ask the gateway's `/auth/me` which user a session token belongs to.
 *
 * `invalid` means the gateway does not accept the token; `unavailable` means
 * it could not answer, so nothing is known about the token.
 */
export async function checkSessionToken(token: string): Promise<SessionCheck> {
  const VEXA_API_URL = process.env.VEXA_API_URL;
  if (!VEXA_API_URL) return { status: "unavailable" };

  try {
    const res = await fetch(`${VEXA_API_URL}/auth/me`, {
      headers: { "X-API-Key": token },
      cache: "no-store",
      signal: AbortSignal.timeout(10000),
    });
    if (res.status === 401 || res.status === 403) return { status: "invalid" };
    if (!res.ok) return { status: "unavailable" };
    const data = (await res.json()) as { user_id?: unknown; email?: unknown };
    const id =
      typeof data.user_id === "number" && Number.isSafeInteger(data.user_id)
        ? String(data.user_id)
        : typeof data.user_id === "string" && /^\d+$/.test(data.user_id)
          ? data.user_id
          : null;
    if (!id) return { status: "invalid" };
    return {
      status: "valid",
      user: { id, email: typeof data.email === "string" ? data.email : "" },
    };
  } catch {
    return { status: "unavailable" };
  }
}
