// The sitemap and robots name the address of the deployment that runs, read when they are asked for.
import { afterEach, describe, expect, it, vi } from "vitest";
import sitemap, { dynamic as sitemapIsDynamic } from "@/app/sitemap";
import robots, { dynamic as robotsIsDynamic } from "@/app/robots";

afterEach(() => vi.unstubAllEnvs());

const clear = () => {
  for (const name of ["NEXT_PUBLIC_BASE_URL", "NEXT_PUBLIC_APP_URL", "NEXTAUTH_URL"]) vi.stubEnv(name, "");
};

describe("the sitemap and robots", () => {
  it("are made for each request, not once at the build", () => {
    expect(sitemapIsDynamic).toBe("force-dynamic");
    expect(robotsIsDynamic).toBe("force-dynamic");
  });

  it("name the deployment's own address", () => {
    clear();
    vi.stubEnv("NEXTAUTH_URL", "https://vexa.example.test/");
    expect(sitemap().map((page) => page.url)).toEqual(["https://vexa.example.test/login"]);
    expect(robots().sitemap).toBe("https://vexa.example.test/sitemap.xml");
  });

  it("name no address of anyone else's when the deployment names none", () => {
    clear();
    expect(sitemap()).toEqual([]);
    expect(robots().sitemap).toBeUndefined();
    expect(JSON.stringify([sitemap(), robots()])).not.toContain("vexa.ai");
  });

  it("name the address sign-in mail uses, whatever else is set", () => {
    clear();
    vi.stubEnv("NEXT_PUBLIC_BASE_URL", "dashboard.example.test");
    vi.stubEnv("NEXT_PUBLIC_APP_URL", "https://app.example.test");
    vi.stubEnv("NEXTAUTH_URL", "https://auth.example.test");
    expect(sitemap().map((page) => page.url)).toEqual(["https://app.example.test/login"]);
    vi.stubEnv("NEXT_PUBLIC_APP_URL", "");
    expect(robots().sitemap).toBe("https://auth.example.test/sitemap.xml");
  });
});
