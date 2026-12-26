import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { WebhookDeliveryAttempt } from "@/stores/webhook-store";

const store = vi.hoisted(() => ({ attempts: [] as WebhookDeliveryAttempt[] }));
vi.mock("@/stores/webhook-store", () => ({
  useWebhookStore: () => ({
    meetingDeliveries: store.attempts,
    isLoadingMeetingDeliveries: false,
    fetchMeetingDeliveries: () => {},
  }),
}));

import { WebhookDeliverySection, deliveryRowKey } from "@/components/webhooks/webhook-delivery-section";

const row = (over: Partial<WebhookDeliveryAttempt>): WebhookDeliveryAttempt => ({
  attempt: 1, timestamp: "2026-01-01T10:00:00Z", endpoint_url: "receiver.example.test",
  response_status: null, response_time_ms: null, success: false, ...over,
});
const section = (...attempts: WebhookDeliveryAttempt[]) => {
  store.attempts = attempts;
  return renderToStaticMarkup(createElement(WebhookDeliverySection, { meetingId: "7" }));
};

describe("a meeting's webhook delivery row", () => {
  it("states no time the ledger did not measure", () => {
    expect(section(row({ success: true, response_status: 200, outcome: "delivered" }))).not.toContain("30s");
  });

  it("shows a measured time", () => {
    expect(section(row({ success: true, response_status: 200, response_time_ms: 1500 }))).toContain("1.5s");
  });

  it("names the outcome of a send that got no answer, not a timeout", () => {
    const html = section(row({ outcome: "blocked" }));
    expect(html).toContain("blocked");
    expect(html).not.toContain("timeout");
  });

  it("marks a send with no answer neither green nor red, dot and badge alike", () => {
    const html = section(row({ outcome: "queued" }));
    expect(html).not.toContain("bg-red-");
    expect(html).not.toContain("bg-emerald-");
  });

  it("gives each retry of one event a row of its own", () => {
    const first = row({ event_id: "evt_1", attempt: 1 });
    const retry = row({ event_id: "evt_1", attempt: 2 });
    expect(deliveryRowKey(first, 0)).not.toBe(deliveryRowKey(retry, 1));
  });
});
