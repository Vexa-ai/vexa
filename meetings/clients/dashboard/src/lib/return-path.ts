/**
 * Where a page may send the browser when a provider's sign-in page is done: a path of this dashboard, or
 * /meetings. A browser reads `//host` and `/\host` as another site and drops tabs and line breaks first,
 * so the address is judged as a browser reads it.
 */
export function returnPath(asked: unknown): string {
  const own = "http://dashboard.invalid";
  if (typeof asked === "string" && asked.startsWith("/") && URL.canParse(asked, own)) {
    const { origin, pathname, search, hash } = new URL(asked, own);
    if (origin === own && !pathname.startsWith("//")) return `${pathname}${search}${hash}`;
  }
  return "/meetings";
}
