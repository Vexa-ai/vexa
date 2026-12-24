import { readFileSync } from "node:fs";
import path from "node:path";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** The dashboard against the identity.v1 goldens. admin-api's own tests hold its routes to the same files. */
const GOLDEN = path.resolve(__dirname, "../../../shared/contracts/identity.v1/golden");
const golden = (name: string) => JSON.parse(readFileSync(path.join(GOLDEN, `${name}.json`), "utf8"));

const PATHS = golden("AdminPaths.all");
const ACCOUNT = golden("AdminAccount.member");
const KEYS = golden("AdminKeys.member");
const MINTED = golden("AdminKeyMinted.sign-in");

vi.mock("@/lib/auth-utils", () => ({ getAuthenticatedUserId: async () => String(ACCOUNT.id) }));

import { DELETE as revokeKey } from "@/app/api/profile/keys/[id]/route";
import { GET as listKeys } from "@/app/api/profile/keys/route";
import { createUser, createUserToken, findUserByEmail, getUserById } from "@/lib/vexa-admin-api";

const at = (shape: string, ids: Record<string, string> = {}) =>
  Object.entries({ user_id: String(ACCOUNT.id), ...ids }).reduce(
    (p, [name, id]) => p.replace(`{${name}}`, encodeURIComponent(id)), PATHS[shape] as string);

interface Asked { route: string; query: Record<string, string>; body: unknown; key: string | null }
let asked: Asked[] = [];

/** admin-api: the contract's routes, each with its golden answer, and 404 for anything else. */
const ANSWERS: Record<string, () => Response> = {
  [`GET ${at("AdminAccount")}`]: () => Response.json(ACCOUNT),
  [`GET ${at("AdminAccountByEmail", { email: ACCOUNT.email })}`]: () => Response.json(ACCOUNT),
  [`POST ${at("AdminAccountCreate")}`]: () => Response.json(ACCOUNT, { status: 201 }),
  [`GET ${at("AdminKeys")}`]: () => Response.json(KEYS),
  [`POST ${at("AdminKeys")}`]: () => Response.json(MINTED, { status: 201 }),
  [`DELETE ${at("AdminKey", { key_id: String(KEYS[0].id) })}`]: () => new Response(null, { status: 204 }),
};

beforeEach(() => {
  asked = [];
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "admin-key");
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const url = new URL(input);
    const route = `${init.method ?? "GET"} ${url.pathname}`;
    asked.push({
      route,
      query: Object.fromEntries(url.searchParams),
      body: init.body ? JSON.parse(String(init.body)) : undefined,
      key: new Headers(init.headers).get("X-Admin-API-Key"),
    });
    return ANSWERS[route]?.() ?? Response.json({ detail: "Not Found" }, { status: 404 });
  });
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("a sign-in", () => {
  it("finds the account by its address and by its id", async () => {
    expect((await findUserByEmail(ACCOUNT.email)).data).toEqual(ACCOUNT);
    expect((await getUserById(String(ACCOUNT.id))).data).toEqual(ACCOUNT);
    expect(asked.every((a) => a.key === "admin-key")).toBe(true);
  });

  it("asks for an account as the contract states it", async () => {
    expect((await createUser({ email: ACCOUNT.email })).data).toEqual(ACCOUNT);
    expect(asked[0].body).toEqual(golden("AdminAccountCreate.member"));
  });

  it("mints the key its cookie carries", async () => {
    expect((await createUserToken(String(ACCOUNT.id))).data?.token).toBe(MINTED.token);
    expect(asked[0].query).toEqual(golden("AdminKeyMint.sign-in"));
  });
});

describe("a person's keys", () => {
  it("are the ones they made, each with its dates", async () => {
    const { keys } = await (await listKeys(new NextRequest("http://localhost:3000/api/profile/keys"))).json();
    const own = KEYS.filter((k: { sign_in: boolean }) => !k.sign_in);
    expect(keys).toEqual(own.map((k: Record<string, unknown>) => ({
      id: String(k.id), scopes: k.scopes, name: k.name, created_at: k.created_at,
      last_used_at: k.last_used_at, expires_at: k.expires_at,
    })));
  });

  it("are revoked by id", async () => {
    const id = String(KEYS[0].id);
    const res = await revokeKey(new NextRequest(`http://localhost:3000/api/profile/keys/${id}`, { method: "DELETE" }),
      { params: Promise.resolve({ id }) });
    expect(res.status).toBe(200);
    expect(asked.at(-1)?.route).toBe(`DELETE ${at("AdminKey", { key_id: id })}`);
  });
});
