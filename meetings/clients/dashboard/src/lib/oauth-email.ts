/**
 * Whether an OAuth sign-in proves the person owns the email address it carries. Accounts are matched
 * by email, so an address the provider merely repeats would open somebody else's account.
 */

/** The `error` the login page receives when a sign-in is refused for one of these reasons. */
export const EMAIL_NOT_CONFIRMED = "EmailNotConfirmed";
export const PROVIDER_ACCOUNT_MISMATCH = "ProviderAccountMismatch";
export const SIGN_IN_UNAVAILABLE = "SigninUnavailable";

/** Tenant values that admit accounts of any directory. */
const SHARED_TENANTS = new Set(["", "common", "organizations", "consumers"]);

export function oauthEmailIsConfirmed(
  provider: string,
  profile: Record<string, unknown> | undefined,
  tenantId: string | undefined
): boolean {
  if (provider === "google") return profile?.email_verified === true;
  if (provider === "azure-ad") {
    // One tenant's administrator vouches for its addresses. A shared tenant admits any directory, whose
    // administrator can write any address; there Microsoft's `xms_edov` claim must confirm it.
    if (!SHARED_TENANTS.has((tenantId || "").trim().toLowerCase())) return true;
    const confirmed = profile?.xms_edov;
    return confirmed === true || confirmed === 1 || confirmed === "1" || confirmed === "true";
  }
  return false;
}

/** What the login page tells the person; null for any other error. */
export function signInErrorMessage(error: string | null): string | null {
  if (error === PROVIDER_ACCOUNT_MISMATCH) {
    return (
      "You were not signed in: this email address is tied to another Google or Microsoft account. " +
      "Use that account or an emailed sign-in link, or ask your administrator."
    );
  }
  if (error === SIGN_IN_UNAVAILABLE) return "Sign-in is unavailable right now. Try again in a minute.";
  if (error !== EMAIL_NOT_CONFIRMED) return null;
  return (
    "You were not signed in: Google or Microsoft did not confirm that this email address is yours. " +
    "Verify the address with your provider, or ask your administrator."
  );
}
