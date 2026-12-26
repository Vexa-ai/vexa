/**
 * The secret that signs the admin session, and from which the key of the sign-in links is made.
 *
 * There is no fallback: without a JWT_SECRET of at least 32 bytes both are refused rather than
 * signed with a guessable key.
 */
import { MIN_SECRET_BYTES, signingSecret } from "@/lib/sign-in-link/mint.mjs";

export const JWT_SECRET_NOT_CONFIGURED = {
  error: `Email sign-in is not configured on this dashboard (JWT_SECRET is not set, or shorter than ${MIN_SECRET_BYTES} bytes).`,
  code: "JWT_SECRET_NOT_CONFIGURED",
} as const;

export function getJwtSecret(): string | null {
  return signingSecret(process.env);
}
