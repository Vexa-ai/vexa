import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

const ROTATED = "whsec_test_rotated_value_0001";
const noop = () => {};
const store = vi.hoisted(() => ({ revealedSecret: null as string | null }));

vi.mock("@/stores/webhook-store", () => ({
  useWebhookStore: () => ({
    config: { endpoint_url: "https://receiver.example.test/hook", signing_secret_masked: "whsec_••••0001", events: {} },
    deliveries: [],
    stats: { total: 0, delivered: 0, retrying: 0, failed: 0 },
    isLoading: false,
    ledgerUnavailable: false,
    isLoadingConfig: false,
    isSavingConfig: false,
    statusFilter: "all",
    timeRange: "7d",
    setStatusFilter: noop,
    setTimeRange: noop,
    setUserId: noop,
    fetchDeliveries: noop,
    fetchConfig: noop,
    saveConfig: noop,
    testWebhook: noop,
    rotateSecret: noop,
    revealedSecret: store.revealedSecret,
    clearRevealedSecret: noop,
  }),
}));

import WebhooksPage from "@/app/webhooks/page";

describe("the webhooks page after a rotation", () => {
  it("shows the new secret in the clear, once", () => {
    store.revealedSecret = ROTATED;
    const html = renderToStaticMarkup(createElement(WebhooksPage));
    expect(html).toContain(ROTATED);
    expect(html).toContain("it is not shown again");
  });

  it("shows no clear secret otherwise", () => {
    store.revealedSecret = null;
    expect(renderToStaticMarkup(createElement(WebhooksPage))).not.toContain(ROTATED);
  });
});

describe("the webhooks page's rotated secret on a later visit", () => {
  // Effects do not run in a render on the server; the page's markup is read.
  it("is cleared when the page opens as well as when it closes", async () => {
    const { readFileSync } = await import("node:fs");
    const page = readFileSync(new URL("../src/app/webhooks/page.tsx", import.meta.url), "utf8");
    expect(page).toMatch(/useEffect\(\(\) => \{\s*clearRevealedSecret\(\);\s*return clearRevealedSecret;\s*\}, \[clearRevealedSecret\]\);/);
  });
});
