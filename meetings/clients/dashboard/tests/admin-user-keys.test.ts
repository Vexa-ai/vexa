import { readFileSync } from "node:fs";
import path from "node:path";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The operator's page of one user, against the identity.v1 goldens admin-api answers with. Each call the
 * page makes goes through the dashboard's own admin proxy, as in a browser.
 */
const GOLDEN = path.resolve(__dirname, "../../../shared/contracts/identity.v1/golden");
const golden = (name: string) => JSON.parse(readFileSync(path.join(GOLDEN, `${name}.json`), "utf8"));
const ACCOUNT = golden("AdminAccount.member");
const KEYS: { id: number; sign_in: boolean }[] = golden("AdminKeys.member");
const ID = String(ACCOUNT.id);

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ value: "admin-session" }) }) }));
vi.mock("@/lib/admin-session", () => ({ ADMIN_COOKIE_NAME: "admin", checkAdminSessionValue: () => ({ valid: true }) }));

import * as proxy from "@/app/api/admin/[...path]/route";
import { useAdminStore } from "@/stores/admin-store";

let keys: typeof KEYS;
let asked: string[];
let listFails: boolean;

/** admin-api: the contract's routes, each with its golden answer. A revoke answers 204 with no body. */
function adminApi(route: string): Response {
  if (route === `GET /admin/users/${ID}`) return Response.json(ACCOUNT);
  if (route === `GET /admin/users/${ID}/tokens`) {
    return listFails ? Response.json({ detail: "busy" }, { status: 503 }) : Response.json(keys);
  }
  const revoked = route.match(/^DELETE \/admin\/tokens\/(\d+)$/);
  if (revoked) {
    keys = keys.filter((k) => k.id !== Number(revoked[1]));
    return new Response(null, { status: 204 });
  }
  return Response.json({ detail: "Not Found" }, { status: 404 });
}

beforeEach(() => {
  keys = [...KEYS];
  asked = [];
  listFails = false;
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
  useAdminStore.setState(useAdminStore.getInitialState(), true);
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    if (url.startsWith("http://admin.test/")) {
      const route = `${method} ${new URL(url).pathname}`;
      asked.push(route);
      return adminApi(route);
    }
    const parts = url.replace(/^\/api\/admin\//, "").split("/");
    const handler = proxy[method as keyof typeof proxy] as (r: NextRequest, c: object) => Promise<Response>;
    return handler(new NextRequest(`http://dashboard.test${url}`, init as never), { params: Promise.resolve({ path: parts }) });
  });
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the keys of one user, on the operator's page", () => {
  it("are listed, those of signed-in browsers left out", async () => {
    await useAdminStore.getState().fetchUser(ID);
    const ids = useAdminStore.getState().tokens.map((k) => k.id);
    expect(ids).toEqual(KEYS.filter((k) => !k.sign_in).map((k) => k.id));
    expect(ids.length).toBeGreaterThan(0);
  });

  it("are not listed when identity does not say which belong to signed-in browsers", async () => {
    keys = KEYS.map(({ sign_in: _, ...k }) => k) as typeof KEYS;
    await useAdminStore.getState().fetchUser(ID);
    expect(useAdminStore.getState().tokens).toEqual([]);
  });

  it("can be revoked through the dashboard, and are asked again after, so the list is what admin-api holds", async () => {
    await useAdminStore.getState().fetchUser(ID);
    const [first] = useAdminStore.getState().tokens;
    expect(await useAdminStore.getState().revokeToken(ID, String(first.id))).toBe(true);
    expect(asked.at(-2)).toBe(`DELETE /admin/tokens/${first.id}`);
    expect(asked.at(-1)).toBe(`GET /admin/users/${ID}/tokens`);
    expect(useAdminStore.getState().tokens.map((k) => k.id)).not.toContain(first.id);
    expect(useAdminStore.getState().error).toBeNull();
  });

  it("leave the user's page up when they cannot be listed, and say so", async () => {
    listFails = true;
    await useAdminStore.getState().fetchUser(ID);
    const state = useAdminStore.getState();
    expect(state.selectedUser?.email).toBe(ACCOUNT.email);
    expect(state.error).toBeNull();
    expect(state.tokensError).not.toBeNull();
  });
});
