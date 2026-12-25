import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { WebhookDelivery } from "@/stores/webhook-store";

const noop = () => {};
const row: WebhookDelivery = {
  id: "e1", event: "meeting.completed", meeting_id: "7", meeting_name: "Meeting 7", status: "suppressed",
  outcome: "blocked", source: "ledger", attempts: 1, max_attempts: 1, response_status: null, response_time_ms: null,
  endpoint_url: "receiver.example.test", created_at: "2026-01-01T10:00:00Z", last_attempt_at: "2026-01-01T10:00:00Z",
};

vi.mock("@/stores/webhook-store", () => ({
  useWebhookStore: () => ({
    config: null, deliveries: [row], stats: { total: 1, delivered: 0, retrying: 0, failed: 0 },
    isLoading: false, ledgerUnavailable: false, isLoadingConfig: false, isSavingConfig: false,
    statusFilter: "all", timeRange: "7d", setStatusFilter: noop, setTimeRange: noop, setUserId: noop,
    fetchDeliveries: noop, fetchConfig: noop, saveConfig: noop, testWebhook: noop, rotateSecret: noop,
    revealedSecret: null, clearRevealedSecret: noop,
  }),
}));

import WebhooksPage from "@/app/webhooks/page";

describe("the Webhooks page's delivery table", () => {
  it("states no time and no timeout for a send the ledger records without an answer", () => {
    const html = renderToStaticMarkup(createElement(WebhooksPage));
    expect(html).toContain("blocked");
    expect(html).not.toContain("30s");
    expect(html).not.toContain("timeout");
  });
});
