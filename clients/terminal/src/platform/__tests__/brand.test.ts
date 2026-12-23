import { afterEach, describe, expect, it, vi } from "vitest";

const keys = ["NAME", "ACCENT", "ACCENT_LIGHT", "ON_ACCENT", "FONT", "LOGO_URL"].map((k) => `NEXT_PUBLIC_BRAND_${k}`);

/** BRAND is read once, when the module loads. */
async function brandWith(env: Record<string, string>) {
  for (const k of keys) vi.stubEnv(k, "");
  for (const [k, v] of Object.entries(env)) vi.stubEnv(`NEXT_PUBLIC_BRAND_${k}`, v);
  vi.resetModules();
  return import("../brand");
}
afterEach(() => vi.unstubAllEnvs());

describe("brand", () => {
  it("leaves an unconfigured build as shipped", async () => {
    const { BRAND, brandCss } = await brandWith({ NAME: "   ", ACCENT: " " });
    expect([BRAND.name, BRAND.logo, brandCss()]).toEqual(["Vexa", "/vexa-logo.svg", ""]);
  });

  it("carries what a deployment sets, with an accent of its own for the light theme", async () => {
    const { BRAND, brandCss } = await brandWith({
      NAME: "Acme", ACCENT: "#40a2e3", ACCENT_LIGHT: "#1b7bbb", FONT: '"Helvetica Neue", Arial, sans-serif', LOGO_URL: "/acme.svg",
    });
    expect([BRAND.name, BRAND.logo]).toEqual(["Acme", "/acme.svg"]);
    const [dark, light] = brandCss().split('[data-theme="light"]');
    expect(dark).toContain('--accent:#40a2e3;');
    expect(dark).toContain('--font-sans:"Helvetica Neue", Arial, sans-serif;');
    expect(light).toContain("--accent:#1b7bbb;");
  });

  it("uses the one accent in both themes when there is no second", async () => {
    const { brandCss } = await brandWith({ ACCENT: "oklch(70% .14 240)" });
    expect(brandCss().match(/--accent:oklch/g)).toHaveLength(2);
  });

  it("drops a value that could leave the style declaration, and a logo on another host", async () => {
    for (const bad of ["red;}html{display:none", "red</style><script>x()</script>", "a".repeat(65)]) {
      const { brandCss } = await brandWith({ ACCENT: bad, ON_ACCENT: bad, FONT: `${bad};` });
      expect(brandCss()).toBe("");
    }
    for (const bad of ["https://example.com/a.svg", "//example.com/a.svg", "/\\example.com/a.svg"]) {
      expect((await brandWith({ LOGO_URL: bad })).BRAND.logo).toBe("/vexa-logo.svg");
    }
  });
});
