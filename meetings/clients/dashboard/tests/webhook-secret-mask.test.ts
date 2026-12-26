import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useWebhookStore } from "@/stores/webhook-store";

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ name: "vexa-token", value: "user-token" }) }) }));

// The gateway masks the secret itself; a mask the dashboard made would not be this one.
const GATEWAY_MASK = "<masked by the gateway>";

function gateway(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  expect(String(input)).toBe("http://gateway.test/user/webhook");
  return Promise.resolve(Response.json({
    webhook_url: "https://receiver.example.test/hook",
    webhook_secret_set: true,
    webhook_secret: init?.method === "PUT" ? GATEWAY_MASK : "********0001",
    webhook_events: { "meeting.completed": true },
  }));
}

describe("one webhook secret's mask", () => {
  beforeEach(() => {
    vi.stubEnv("VEXA_API_URL", "http://gateway.test");
    vi.stubGlobal("fetch", vi.fn(gateway));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("is the gateway's after a save", async () => {
    const { PUT } = await import("@/app/api/webhooks/config/route");
    const res = await PUT(new NextRequest("https://dashboard.example.com/api/webhooks/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ endpoint_url: "https://receiver.example.test/hook", signing_secret: "typed-secret-0002" }),
    }));
    expect((await res.json()).signing_secret_masked).toBe(GATEWAY_MASK);
  });

  it("is the gateway's after a rotation", async () => {
    const { POST } = await import("@/app/api/webhooks/rotate-secret/route");
    expect((await (await POST()).json()).signing_secret_masked).toBe(GATEWAY_MASK);
  });

  it("is the route's on the page after a rotation, not one of the page's own", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      Response.json({ signing_secret: "whsec_test_value_0002", signing_secret_masked: GATEWAY_MASK })));
    useWebhookStore.setState({
      config: { endpoint_url: "https://receiver.example.test/hook", signing_secret_masked: "********0001", events: {} },
    });
    await useWebhookStore.getState().rotateSecret();
    expect(useWebhookStore.getState().config?.signing_secret_masked).toBe(GATEWAY_MASK);
  });
});
