import { describe, expect, it, vi } from "vitest";
import jwt from "jsonwebtoken";
import { linkToken, signinLink } from "../scripts/signin-link.mjs";

const SECRET = "s".repeat(64);
const ENV = {
  JWT_SECRET: SECRET,
  VEXA_ADMIN_API_URL: "http://admin-api:8001",
  VEXA_ADMIN_API_KEY: "key",
  NEXT_PUBLIC_APP_URL: "https://vexa.example.com/",
};
const answer = (status: number) => ({ ok: status < 400, status }) as Response;

describe("signin-link", () => {
  it("signs the token the verify route accepts, for 15 minutes", () => {
    const payload = jwt.verify(linkToken("a@example.com", SECRET), SECRET, { algorithms: ["HS256"] }) as jwt.JwtPayload;
    expect(payload).toMatchObject({ email: "a@example.com", type: "magic-link" });
    expect(payload.exp! - payload.iat!).toBe(900);
  });

  it("makes sure the account exists before printing the link", async () => {
    const fetch = vi.fn().mockResolvedValue(answer(201));
    const link = await signinLink("a@example.com", ENV, fetch);
    expect(link.startsWith("https://vexa.example.com/auth/verify?token=")).toBe(true);
    expect(fetch.mock.calls[0][0]).toBe("http://admin-api:8001/admin/users");
  });

  it("prints nothing when admin-api refuses or the secret is weak", async () => {
    await expect(signinLink("a@example.com", ENV, vi.fn().mockResolvedValue(answer(401)))).rejects.toThrow("401");
    await expect(signinLink("a@example.com", { ...ENV, JWT_SECRET: "short" }, vi.fn())).rejects.toThrow("JWT_SECRET");
  });
});
