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
 * The address search engines are given, or null when the deployment names none. Read through a
 * variable and at request time: a build puts the value it has into every process.env.NEXT_PUBLIC_*
 * that is written out, and the address belongs to the deployment, not to the image.
 */
export function siteAddress(): string | null {
  const env = process.env;
  const configured = (env.NEXT_PUBLIC_BASE_URL || env.NEXT_PUBLIC_APP_URL || env.NEXTAUTH_URL || "").trim();
  return configured ? publicAddress(configured) : null;
}
