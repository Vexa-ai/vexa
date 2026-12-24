/**
 * The provider's own, lasting id of the person who signs in, and the account's tie to it. An email address
 * can be given to another person; this id cannot. admin-api keeps it on the account.
 */
import { PROVIDER_ACCOUNT_MISMATCH, SIGN_IN_UNAVAILABLE } from "@/lib/oauth-email";
import { bindProviderSubject } from "@/lib/vexa-admin-api";

const text = (value: unknown) => (typeof value === "string" ? value.trim() : "");

/** `google:<sub>` or `microsoft:<tenant>:<object>`: the form admin-api stores. Null when the provider sent no id. */
export function providerSubject(provider: string, profile: Record<string, unknown> | undefined): string | null {
  if (provider === "google") {
    const sub = text(profile?.sub);
    return sub ? `google:${sub}` : null;
  }
  if (provider === "azure-ad") {
    const tenant = text(profile?.tid).toLowerCase();
    const object = text(profile?.oid).toLowerCase();
    return tenant && object ? `microsoft:${tenant}:${object}` : null;
  }
  return null;
}

/**
 * Tie the account to this id at its first sign-in through the provider, and compare at every later one.
 * Null when the sign-in may go on, otherwise the `error` for the login page. Only admin-api's clear yes counts.
 */
export async function providerSubjectRefusal(userId: string, subject: string): Promise<string | null> {
  const answer = await bindProviderSubject(userId, subject);
  if (answer.success && (answer.data?.bound === "first" || answer.data?.bound === "same")) return null;
  return answer.error?.code === "CONFLICT" ? PROVIDER_ACCOUNT_MISMATCH : SIGN_IN_UNAVAILABLE;
}
