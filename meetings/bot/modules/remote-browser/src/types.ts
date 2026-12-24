/**
 * The two words the rest of the package speaks: which platform a session is for, and the answer
 * to "is this browser signed in".
 */
/** The platforms a signed-in session can be held for. */
export type AuthPlatform = "zoom" | "google" | "teams";

/** The answer to "is this browser signed in". */
export interface LoginStatus {
  loggedIn: boolean;
  /** The signed-in account, when it can be read. */
  user?: string;
  /** The evidence in words: platform, settled host and path, and the booleans. Never a query, a fragment or a cookie value. */
  detail?: string;
}
