import { channel } from "node:diagnostics_channel";
import { appendMutableCookies, MutableRequestCookiesAdapter } from "next/dist/server/web/spec-extension/adapters/request-cookies";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type CookieStore = ReturnType<typeof MutableRequestCookiesAdapter.wrap>;
const sessionCookies = vi.hoisted(() => ({ set: vi.fn(), store: undefined as unknown }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: () => undefined,
    set: (...cookie: Parameters<CookieStore["set"]>) => {
      sessionCookies.set(...cookie);
      (sessionCookies.store as CookieStore).set(...cookie);
    },
    delete: (name: string) => (sessionCookies.store as CookieStore).delete(name),
  }),
}));
const mail = vi.hoisted(() => ({ sent: vi.fn() }));
vi.mock("@/lib/email", () => ({ sendMagicLinkEmail: mail.sent }));

import { POST as adminSignOut } from "@/app/api/auth/admin-logout/route";
import { POST as adminSignIn } from "@/app/api/auth/admin-verify/route";
import { POST as signOut } from "@/app/api/auth/logout/route";
import { POST as ask } from "@/app/api/auth/send-magic-link/route";
import { POST as verify } from "@/app/api/auth/verify/route";
import { fromOwnPage } from "@/lib/same-origin";
import { clientAddress, clientAddressOf, stampRequests, trustedProxies } from "@/lib/sign-in-link/client-address";
import { _deliveriesDone } from "@/lib/sign-in-link/delivery";
import { linkKey, mintLinkToken, sign, signingSecret } from "@/lib/sign-in-link/mint.mjs";
import { _forgetCounts, takeLinkRequest } from "@/lib/sign-in-link/rate-limit";
import { browserValue, mintForBrowser, readLink } from "@/lib/sign-in-link/token";
import { signinLink } from "../scripts/signin-link.mjs";

const SITE = "https://vexa.example.com";
const MEMBER = "member@example.com";
const NOW = 1_800_000_000_000;

/** admin-api: who has an account, which links are used, and the counts. `down` takes the last two away. */
let used: Set<string>;
let counts: Map<string, number>;
let down: boolean;
let usersDown: boolean;

async function adminApi(url: string, init?: RequestInit) {
  const path = new URL(url).pathname;
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  const answer = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
  if (path === "/admin/signin-links/redeem") {
    if (down) return answer({ detail: "unavailable" }, 503);
    if (used.has(body.jti)) return answer({ detail: "used" }, 409);
    used.add(body.jti);
    return answer({ first: true });
  }
  if (path === "/admin/rate/take") {
    if (down) return answer({ detail: "unavailable" }, 503);
    const count = (counts.get(body.key) ?? 0) + 1;
    counts.set(body.key, count);
    return answer({ allowed: count <= body.limit, count });
  }
  if (path === "/admin/signin-admission") return answer({ admitted: false, list_set: false });
  if (path.startsWith("/admin/users/email/")) {
    if (usersDown) return answer({ detail: "down" }, 500);
    return path.endsWith(encodeURIComponent(MEMBER)) ? answer({ id: "1", email: MEMBER }) : answer({ detail: "no" }, 404);
  }
  if (path.endsWith("/tokens")) return answer({ token: "a-token" });
  throw new Error(`unexpected ${path}`);
}

beforeEach(() => {
  used = new Set();
  counts = new Map();
  down = usersDown = false;
  vi.stubGlobal("fetch", vi.fn(adminApi));
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "an-admin-key");
  vi.stubEnv("JWT_SECRET", "a-secret-only-these-tests-use-0123456789");
  vi.stubEnv("NEXTAUTH_URL", SITE);
  vi.stubEnv("NEXT_PUBLIC_APP_URL", "");
  vi.stubEnv("ALLOW_REGISTRATIONS", "false");
  vi.stubEnv("SMTP_HOST", "relay.example.com");
  vi.stubEnv("SMTP_FROM", "vexa@example.com");
  for (const level of ["log", "warn", "error"] as const) vi.spyOn(console, level).mockImplementation(() => {});
});
afterEach(() => {
  _forgetCounts();
  mail.sent.mockReset();
  sessionCookies.set.mockReset();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const request = (path: string, body: unknown, headers: Record<string, string>) =>
  new NextRequest(`${SITE}${path}`, { method: "POST", body: JSON.stringify(body), headers });

const FROM_US = { origin: SITE };

/** A route's answer as Next sends it: what went into `cookies()` is written into the answer's own Set-Cookie lines,
 *  and those are read and written anew. */
async function serve(route: (request: NextRequest) => Promise<Response>, asked: NextRequest): Promise<Response> {
  const store = MutableRequestCookiesAdapter.wrap(asked.cookies as never);
  sessionCookies.store = store;
  const answer = await route(asked);
  const headers = new Headers(answer.headers);
  appendMutableCookies(headers, store);
  return new Response(answer.body, { status: answer.status, headers });
}

/** What a browser keeps: it sends a cookie only to the paths under the cookie's own. */
class Browser {
  private kept = new Map<string, { value: string; path: string }>();

  async post(route: (request: NextRequest) => Promise<Response>, path: string, body: unknown, headers: Record<string, string> = FROM_US) {
    const cookie = [...this.kept]
      .filter(([, { path: own }]) => path === own || path.startsWith(own.endsWith("/") ? own : `${own}/`))
      .map(([name, { value }]) => `${name}=${value}`).join("; ");
    const answer = await serve(route, request(path, body, { ...headers, cookie }));
    for (const line of answer.headers.getSetCookie()) {
      const [, name, value] = line.match(/^([^=]+)=([^;]*)/)!;
      if (/max-age=0/i.test(line)) this.kept.delete(name);
      else this.kept.set(name, { value, path: line.match(/path=([^;]*)/i)![1] });
    }
    return answer;
  }

  /** Ask for a link, and wait for the mail. */
  async askFor(email: string) {
    mail.sent.mockClear();
    const answer = await this.post(ask, "/api/auth/send-magic-link", { email });
    await _deliveriesDone();
    const link: string | undefined = mail.sent.mock.calls[0]?.[1];
    return { answer, token: link ? new URL(link).searchParams.get("token")! : "" };
  }

  open(token: string, headers?: Record<string, string>) {
    return this.post(verify, "/api/auth/verify", { token }, headers);
  }
}
const askFor = (email: string) => new Browser().askFor(email);
const code = async (answer: Response) => [answer.status, (await answer.json()).code];

describe("a mailed link", () => {
  it("signs in once, in the browser that asked for it", async () => {
    const [asking, other, empty] = [new Browser(), new Browser(), new Browser()];
    const { token } = await asking.askFor(MEMBER);
    await other.askFor("else@example.com");

    // Another browser is turned away before the link is used up.
    expect(await code(await empty.open(token))).toEqual([403, "OTHER_BROWSER"]);
    expect(await code(await other.open(token))).toEqual([403, "OTHER_BROWSER"]);
    expect(used.size).toBe(0);

    const answer = await asking.open(token);
    expect(answer.status).toBe(200);
    const lines = answer.headers.getSetCookie();
    expect(lines.map((line) => line.split("=")[0]).sort()).toEqual(["vexa-signin-bind", "vexa-signin-known", "vexa-token", "vexa-user-info"]);
    // What is left for the limits names the address to nobody, and goes to the sign-in routes only.
    const known = lines.find((line) => line.startsWith("vexa-signin-known="))!;
    expect(known).toMatch(/^vexa-signin-known=[A-Za-z0-9_-]{43}; Path=\/api\/auth;.*HttpOnly/);
    // The browser drops its mark: the same path, and an end that has passed.
    expect(lines.find((line) => line.startsWith("vexa-signin-bind="))).toMatch(/^vexa-signin-bind=; Path=\/api\/auth;.*Max-Age=0/);
    for (const line of lines.filter((line) => !line.startsWith("vexa-signin-"))) {
      expect(line).toMatch(/Path=\/;.*Max-Age=2592000/);
    }
  });

  it("does not sign in a second time", async () => {
    const browser = new Browser();
    const { token } = await browser.askFor(MEMBER);
    expect((await browser.open(token)).status).toBe(200);
    // The sign-in took the browser's mark away, and with it every other link that was asked for before.
    expect(await code(await browser.open(token))).toEqual([403, "OTHER_BROWSER"]);

    // Two tabs with the same link: both still send the mark, and one signs in.
    const next = (await browser.askFor(MEMBER)).token;
    const both = await Promise.all([browser.open(next), browser.open(next)]);
    expect((await Promise.all(both.map(code))).sort()).toEqual([[200, undefined], [401, "LINK_USED"]]);
  });

  it("stays unused, and signs nobody in, while the record of used links cannot answer", async () => {
    const browser = new Browser();
    const { token } = await browser.askFor(MEMBER);
    down = true;
    expect(await code(await browser.open(token))).toEqual([503, "SERVICE_UNAVAILABLE"]);
    expect(sessionCookies.set).not.toHaveBeenCalled();
    down = false;
    expect((await browser.open(token)).status).toBe(200);
  });

  it("still works after the person asked for another", async () => {
    const browser = new Browser();
    const first = await browser.askFor(MEMBER);
    await browser.askFor(MEMBER);
    expect((await browser.open(first.token)).status).toBe(200);
  });

  it.each([0, 1, 2, 3, 4])("still works after a sixth request that mails nothing: link %i of five", async (index) => {
    const browser = new Browser();
    const tokens: string[] = [];
    for (let i = 0; i < 5; i++) tokens.push((await browser.askFor(MEMBER)).token);
    expect((await browser.askFor(MEMBER)).token).toBe("");
    expect((await browser.open(tokens[index])).status).toBe(200);
  });

  it("leaves its browser's mark where only the sign-in routes get it", async () => {
    const mark = (await askFor(MEMBER)).answer.headers.get("set-cookie")!;
    for (const part of ["Path=/api/auth;", "HttpOnly", "Secure", "SameSite=lax"]) {
      expect(`${mark};`.toLowerCase()).toContain(part.toLowerCase());
    }
  });
});

describe("a sign-in or sign-out", () => {
  const ROUTES = {
    "send-magic-link": ask, verify, logout: signOut, "admin-verify": adminSignIn, "admin-logout": adminSignOut,
  };

  it.each(Object.entries(ROUTES))("%s is taken only from a page of this dashboard", async (name, route) => {
    const elsewhere: Record<string, string>[] = [
      {},
      { origin: "https://other.example.net" },
      { origin: "https://other.example.net", "sec-fetch-site": "cross-site", "content-type": "text/plain" },
      { origin: "null", "sec-fetch-site": "cross-site" },
    ];
    for (const headers of elsewhere) {
      const answer = await route(request(`/api/auth/${name}`, { email: MEMBER, token: "an-admin-key" }, headers));
      expect(await code(answer)).toEqual([403, "OTHER_ORIGIN"]);
      expect(answer.headers.get("set-cookie")).toBeNull();
    }
    expect(fetch).not.toHaveBeenCalled();
    expect(sessionCookies.set).not.toHaveBeenCalled();
  });

  it("without mail is no different", async () => {
    vi.stubEnv("SMTP_HOST", "");
    vi.stubEnv("VEXA_ALLOW_DIRECT_LOGIN", "true");
    const signIn = (headers: Record<string, string>) => serve(ask, request("/api/auth/send-magic-link", { email: MEMBER }, headers));
    expect(await code(await signIn({ "sec-fetch-site": "cross-site" }))).toEqual([403, "OTHER_ORIGIN"]);
    expect(sessionCookies.set).not.toHaveBeenCalled();
    expect((await signIn(FROM_US)).status).toBe(200);
  });
});

describe("the answer to a request for a link", () => {
  it("is the same for a known, an unknown and a limited address, and when admin-api or the relay fails", async () => {
    const seen = new Set<string>();
    const note = async (answer: Response) => {
      const mark = (answer.headers.get("set-cookie") ?? "").replace(/bind=[^;]+/, "bind=x").replace(/Expires=[^;]+/, "");
      seen.add(JSON.stringify([answer.status, await answer.json(), mark]));
    };
    await note((await askFor(MEMBER)).answer);
    expect(mail.sent).toHaveBeenCalledTimes(1);

    await note((await askFor("stranger@example.net")).answer);
    expect(mail.sent).not.toHaveBeenCalled();

    usersDown = true;
    await note((await askFor(MEMBER)).answer);
    expect(mail.sent).not.toHaveBeenCalled();
    usersDown = false;

    mail.sent.mockRejectedValue(new Error("relay is down"));
    await note((await askFor(MEMBER)).answer);
    mail.sent.mockReset();

    counts.set(`link-to:${MEMBER}`, 25);
    await note((await askFor(MEMBER)).answer);
    expect(mail.sent).not.toHaveBeenCalled();
    expect(seen.size).toBe(1);
  });

  it("does not wait for the mail", async () => {
    let send = () => {};
    mail.sent.mockReturnValue(new Promise<void>((resolve) => (send = resolve)));
    expect((await ask(request("/api/auth/send-magic-link", { email: MEMBER }, FROM_US))).status).toBe(200);
    await vi.waitFor(() => expect(mail.sent).toHaveBeenCalled());
    send();
    await _deliveriesDone();
  });

  it("is 429 for a client that asks too often, whatever the address", async () => {
    counts.set("link-ip:unknown", 20);
    const { answer } = await askFor(MEMBER);
    expect(answer.status).toBe(429);
    expect(answer.headers.get("retry-after")).toBe("60");
    expect(mail.sent).not.toHaveBeenCalled();
  });
});

describe("the limits", () => {
  it("are 5 for an email address from one client, and 20 for a client", async () => {
    for (let i = 0; i < 5; i++) expect(await takeLinkRequest("192.0.2.1", MEMBER)).toBe("ok");
    expect(await takeLinkRequest("192.0.2.1", MEMBER)).toBe("email-limited");
    expect(await takeLinkRequest("192.0.2.9", MEMBER)).toBe("ok"); // the person, elsewhere
    for (let i = 6; i < 20; i++) expect(await takeLinkRequest("192.0.2.1", `p${i}@example.com`)).toBe("ok");
    expect(await takeLinkRequest("192.0.2.1", "p20@example.com")).toBe("client-limited");
    expect(await takeLinkRequest("192.0.2.2", "p20@example.com")).toBe("ok");
  });

  it("stop a flood of mails to one address from many clients", async () => {
    let mailed = 0;
    for (let i = 0; i < 100; i++) if ((await takeLinkRequest(`192.0.2.${i}`, MEMBER)) === "ok") mailed++;
    expect(mailed).toBe(25);
    expect(await takeLinkRequest("192.0.2.200", "else@example.com")).toBe("ok");
  });

  it("count the addresses of one IPv6 network as one client", async () => {
    for (let i = 0; i < 5; i++) expect(await takeLinkRequest(`2001:db8:1:2::${i}`, MEMBER)).toBe("ok");
    expect(await takeLinkRequest("2001:db8:1:2:aaaa:bbbb:cccc:dddd", MEMBER)).toBe("email-limited");
    expect(await takeLinkRequest("2001:db8:1:3::1", MEMBER)).toBe("ok");
  });

  it("let a browser that signed in to the address before ask, whatever strangers asked for", async () => {
    const own = new Browser();
    expect((await own.open((await own.askFor(MEMBER)).token)).status).toBe(200);
    counts.set("link-ip:unknown", 20);
    counts.set(`link-to:${MEMBER}`, 25);

    expect((await askFor(MEMBER)).answer.status).toBe(429); // a browser without the mark
    for (let i = 0; i < 5; i++) expect((await own.askFor(MEMBER)).token).not.toBe("");
    const sixth = await own.askFor(MEMBER);
    expect([sixth.answer.status, sixth.token]).toEqual([200, ""]);
    expect((await own.askFor("else@example.com")).answer.status).toBe(429); // the mark names one address
  });

  it("hold in this process while the shared count cannot answer, over a sliding window", async () => {
    down = true;
    for (let i = 0; i < 5; i++) expect(await takeLinkRequest("192.0.2.1", MEMBER, false, NOW + i * 1000)).toBe("ok");
    expect(await takeLinkRequest("192.0.2.1", MEMBER, false, NOW + 6000)).toBe("email-limited");
    expect(await takeLinkRequest("192.0.2.1", MEMBER, false, NOW + 900_001)).toBe("ok");
    expect(await takeLinkRequest("192.0.2.1", MEMBER, false, NOW + 900_002)).toBe("email-limited");
  });

  it("ask with a key that admin-api takes", async () => {
    await takeLinkRequest("2001:db8::1", "o'neil{x}@example.com");
    expect([...counts.keys()]).toEqual([
      "link-ip:2001:db8:0:0::",
      expect.stringMatching(/^link-pair:[0-9a-f]{64}$/),
      "link-to:o_neil_x_@example.com",
    ]);
  });
});

describe("the client's address", () => {
  const proxies = trustedProxies("10.0.0.0/8, fd00::/8,198.51.100.7,not-an-address,10.0.0.0/99");

  it.each([
    ["the connection's own", "203.0.113.5", "192.0.2.9", "203.0.113.5"],
    ["the last one a named proxy adds", "10.1.2.3", "192.0.2.9, 203.0.113.5", "203.0.113.5"],
    ["the same in IPv6 form", "::ffff:10.1.2.3", "::ffff:203.0.113.5", "203.0.113.5"],
    ["the last one a proxy on this machine adds", "127.0.0.1", "203.0.113.5", "203.0.113.5"],
    ["an IPv6 one", "fd00::2", "2001:db8::1", "2001:db8::1"],
    ["the proxy's when it adds none", "198.51.100.7", undefined, "198.51.100.7"],
    ["unknown without a connection", undefined, "203.0.113.5", "unknown"],
  ])("is %s", (_name, peer, forwarded, expected) => {
    expect(clientAddress(peer, forwarded, proxies)).toBe(expected);
  });

  it("is the one written when the request arrives, over the caller's own header", () => {
    const own = { "x-vexa-client-address": "192.0.2.66" };
    expect(clientAddressOf(new Headers(own))).toBe("unknown");
    stampRequests();
    const arriving = { headers: { ...own }, socket: { remoteAddress: "203.0.113.5" } };
    channel("http.server.request.start").publish({ request: arriving });
    expect(clientAddressOf(new Headers(arriving.headers))).toBe("203.0.113.5");
  });
});

describe("the token", () => {
  const browser = browserValue(undefined);
  const reason = (token: string, now = NOW, cookie = browser) => {
    const link = readLink(token, cookie, now);
    return link.ok ? "ok" : link.reason;
  };
  const signed = (claims: object) => {
    const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
    return `${payload}.${sign(payload, linkKey(process.env)!)}`;
  };

  it("is good for 15 minutes", () => {
    const token = mintForBrowser(MEMBER, browser, NOW)!;
    expect(reason(token, NOW + 899_000)).toBe("ok");
    expect(reason(token, NOW + 900_000)).toBe("expired");
  });

  it("is refused when changed, or signed with another secret", () => {
    const token = mintForBrowser(MEMBER, browser, NOW)!;
    const [payload, signature] = token.split(".");
    const other = Buffer.from(JSON.stringify({ e: "else@example.com" })).toString("base64url");
    for (const bad of ["", "x", payload, `${other}.${signature}`, `${payload}.${signature}x`, `${token}.x`]) {
      expect(reason(bad)).toBe("invalid");
    }
    vi.stubEnv("JWT_SECRET", "another-secret-only-these-tests-use-01234");
    expect(reason(token)).toBe("invalid");
  });

  it("must name its browser or say that it is the operator's, and expire in time", () => {
    const good = { e: MEMBER, x: NOW / 1000 + 900, j: "id", b: "", o: 1 };
    expect(reason(signed(good))).toBe("ok");
    expect(reason(signed({ ...good, o: undefined }))).toBe("invalid");
    expect(reason(signed({ ...good, b: "some-browser" }))).toBe("invalid");
    expect(reason(signed({ ...good, x: good.x + 60 }))).toBe("invalid");
    expect(reason(signed({ ...good, j: "" }))).toBe("invalid");
  });

  it("does not hold the browser's cookie", () => {
    const [payload] = mintForBrowser(MEMBER, browser, NOW)!.split(".");
    expect(Buffer.from(payload, "base64url").toString()).not.toContain(browser);
  });

  it.each(["", "changeme", "vexa-dev-jwt-secret", "default-secret-change-me", " ".repeat(40), "x".repeat(31)])(
    "is not signed with %j",
    (secret) => {
      expect(signingSecret({ JWT_SECRET: secret })).toBeNull();
      expect(mintLinkToken(MEMBER, "operator", { JWT_SECRET: secret })).toBeNull();
    },
  );
});

describe("a page of this dashboard", () => {
  it.each([
    ["the browser says so", { "sec-fetch-site": "same-origin", origin: "null" }, true],
    ["another site", { "sec-fetch-site": "cross-site" }, false],
    ["a sibling host", { "sec-fetch-site": "same-site", origin: SITE }, false],
    ["the configured address", { origin: SITE }, true],
    ["the address it came to", { origin: "http://10.0.0.5:3000", host: "10.0.0.5:3000" }, true],
    ["an address that only begins like ours", { origin: `${SITE}.example.net` }, false],
    ["nothing said", {}, false],
  ])("%s", (_name, headers, expected) => {
    expect(fromOwnPage(new Headers(headers as Record<string, string>))).toBe(expected);
  });
});

describe("the link an operator prints", () => {
  const print = (env: Record<string, string> = {}, fetch = vi.fn().mockResolvedValue({ ok: true, status: 201 })) =>
    signinLink(MEMBER, { ...process.env, NEXTAUTH_URL: `${SITE}/`, ...env }, fetch).then((link) => ({ link, fetch }));

  it("signs in once, in any browser, after the account was made sure of", async () => {
    const { link, fetch } = await print();
    expect(link.startsWith(`${SITE}/auth/verify?token=`)).toBe(true);
    expect(fetch.mock.calls[0][0]).toBe("http://admin.test/admin/users");
    const token = new URL(link).searchParams.get("token")!;
    expect((await new Browser().open(token)).status).toBe(200);
    expect(await code(await new Browser().open(token))).toEqual([401, "LINK_USED"]);
  });

  it("is not printed when admin-api refuses or the secret is weak", async () => {
    await expect(print({}, vi.fn().mockResolvedValue({ ok: false, status: 401 }))).rejects.toThrow("401");
    await expect(print({ JWT_SECRET: "short" })).rejects.toThrow("JWT_SECRET");
  });
});
