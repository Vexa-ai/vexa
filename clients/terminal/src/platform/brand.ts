/** The product name, mark, accent colour and body font of this build.
 *
 *  A deployment sets them as build args (NEXT_PUBLIC_* is inlined by `next build`; see
 *  clients/terminal/Dockerfile) instead of editing source. Unset values keep the shipped look. */

/** A value goes into a <style> block as it is, so one that could end the declaration or the tag is
 *  dropped, not escaped. */
function cssValue(raw: string | undefined, allowed: RegExp, max: number): string {
  const v = (raw ?? "").trim();
  return v.length <= max && allowed.test(v) ? v : "";
}
const color = (raw: string | undefined) => cssValue(raw, /^[#a-zA-Z0-9(),.%\s/-]+$/, 64);

/** The page policy loads images from this origin only: a path, never another host. */
function logoPath(raw: string | undefined): string {
  const v = (raw ?? "").trim();
  return /^\/(?![/\\])[\w./-]+$/.test(v) ? v : "/vexa-logo.svg";
}

export const BRAND = {
  name: process.env.NEXT_PUBLIC_BRAND_NAME?.trim() || "Vexa",
  logo: logoPath(process.env.NEXT_PUBLIC_BRAND_LOGO_URL),
  accent: color(process.env.NEXT_PUBLIC_BRAND_ACCENT),
  /** The accent of the light theme: a colour that reads on a dark page is often too pale on white. */
  accentLight: color(process.env.NEXT_PUBLIC_BRAND_ACCENT_LIGHT),
  /** Text painted on a solid accent. Set it when the theme's own is unreadable on this accent. */
  onAccent: color(process.env.NEXT_PUBLIC_BRAND_ON_ACCENT),
  font: cssValue(process.env.NEXT_PUBLIC_BRAND_FONT, /^[a-zA-Z0-9\s,'"._-]+$/, 200),
};

const accentRules = (accent: string, hover: string) =>
  `--accent:${accent};--accent-hover:color-mix(in srgb,${accent} 88%,${hover});--accent-text:${accent};`
  + `--accent-tint:color-mix(in srgb,${accent} 14%,transparent);`;

/** The rules that put the brand over tokens.css, or "" for an unbranded build. `html:root` outranks
 *  the `:root` of the stylesheet whichever of the two the page loads first. */
export function brandCss(b: Pick<typeof BRAND, "accent" | "accentLight" | "onAccent" | "font"> = BRAND): string {
  const dark = (b.accent && accentRules(b.accent, "white")) + (b.onAccent && `--on-accent:${b.onAccent};`)
    + (b.font && `--font-sans:${b.font};`);
  const light = b.accentLight || b.accent;
  return (dark && `html:root{${dark}}`)
    + (light && `html:root[data-theme="light"]{${accentRules(light, "black")}}`);
}
