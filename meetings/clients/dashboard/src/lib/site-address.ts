// The dashboard's public address, as the deployment names it when it runs.

/** An absolute http(s) address without a login in it, and without a slash at its end; else null. */
export function publicAddress(value: string): string | null {
  try {
    const url = new URL(value);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
    return `${url.origin}${url.pathname}`.replace(/\/+$/, "");
  } catch {
    return null;
  }
}

/**
 * The public address as the deployment sets it, unchecked; "" when it sets none. The one reading of
 * it, for sign-in mail and search engines alike. Read through a variable and at request time: a
 * build puts the value it has into every process.env.NEXT_PUBLIC_* that is written out, and the
 * address belongs to the deployment, not to the image.
 */
export function configuredAddress(): string {
  const env = process.env;
  return env.NEXT_PUBLIC_APP_URL?.trim() || env.NEXTAUTH_URL?.trim() || "";
}

/** The address search engines are given, or null when the deployment names none or no valid one. */
export function siteAddress(): string | null {
  const configured = configuredAddress();
  return configured ? publicAddress(configured) : null;
}
