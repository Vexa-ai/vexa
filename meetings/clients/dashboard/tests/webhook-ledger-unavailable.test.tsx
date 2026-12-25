import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useWebhookStore } from "@/stores/webhook-store";
import { WebhookDeliverySection } from "@/components/webhooks/webhook-delivery-section";

// A render on the server reads a store's first state, so the section's hook answers the state the store reached.
vi.mock("@/stores/webhook-store", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/stores/webhook-store")>();
  return { ...actual, useWebhookStore: Object.assign(() => actual.useWebhookStore.getState(), actual.useWebhookStore) };
});

const section = () => renderToStaticMarkup(createElement(WebhookDeliverySection, { meetingId: "7" }));

describe("a meeting's webhook deliveries when the ledger cannot be read", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("say that the history is unavailable instead of hiding", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ attempts: [], ledger_unavailable: true })));
    await useWebhookStore.getState().fetchMeetingDeliveries("7");
    expect(useWebhookStore.getState().meetingDeliveriesUnavailable).toBe(true);
    expect(section()).toContain("The delivery history cannot be read right now");
  });

  it("are hidden only when the ledger holds none", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ attempts: [], ledger_unavailable: false })));
    await useWebhookStore.getState().fetchMeetingDeliveries("7");
    expect(section()).toBe("");
  });

  it("say that the history is unavailable when the dashboard's own route fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("bad gateway", { status: 502 })));
    await useWebhookStore.getState().fetchMeetingDeliveries("7");
    expect(section()).toContain("The delivery history cannot be read right now");
  });

  it("do not carry an earlier meeting's unavailability over to the next", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ attempts: [], ledger_unavailable: true })));
    await useWebhookStore.getState().fetchMeetingDeliveries("7");
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 404 })));
    await useWebhookStore.getState().fetchMeetingDeliveries("8");
    expect(useWebhookStore.getState().meetingDeliveriesUnavailable).toBe(false);
    expect(section()).toBe("");
  });

  it("name the event of each row", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({
      attempts: [
        { attempt: 1, timestamp: "2026-01-01T10:00:00Z", endpoint_url: "receiver.example.test", response_status: 200,
          response_time_ms: null, success: true, outcome: "delivered", event: "meeting.completed", event_id: "e1" },
        { attempt: 1, timestamp: "2026-01-01T10:00:05Z", endpoint_url: "receiver.example.test", response_status: 200,
          response_time_ms: null, success: true, outcome: "delivered", event: "meeting.started", event_id: "e2" },
      ],
      ledger_unavailable: false,
    })));
    await useWebhookStore.getState().fetchMeetingDeliveries("7");
    const html = section();
    expect(html).toContain("meeting.completed");
    expect(html).toContain("meeting.started");
  });
});
