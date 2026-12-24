import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";

const MASK = "whsec_••••0001";
const noop = () => {};

vi.mock("@/stores/webhook-store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/stores/webhook-store")>()),
  useWebhookStore: () => ({
    config: { endpoint_url: "https://receiver.example.test/hook", signing_secret_masked: MASK, events: {} },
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
    revealedSecret: null,
    clearRevealedSecret: noop,
  }),
}));

import WebhooksPage from "@/app/webhooks/page";
import { webhookSettings } from "@/stores/webhook-store";

describe("the webhook signing secret a person types", () => {
  it("is saved", () => {
    expect(webhookSettings("https://receiver.example.test/hook", { "meeting.completed": true }, " typed-secret ")).toEqual({
      endpoint_url: "https://receiver.example.test/hook",
      events: { "meeting.completed": true },
      signing_secret: "typed-secret",
    });
  });

  it("is not sent when the field is left empty, so the stored secret stays", () => {
    expect(webhookSettings("https://receiver.example.test/hook", {}, "  ")).not.toHaveProperty("signing_secret");
  });

  it("starts from an empty field that shows the stored secret's mask as its hint", () => {
    const html = renderToStaticMarkup(createElement(WebhooksPage));
    expect(html).toContain(`placeholder="${MASK}"`);
  });
});

describe("the field of the webhook signing secret", () => {
  // The page once filled the field with the stored mask in an effect, which a render on the server does not
  // run, so the page's markup is read: nothing puts the mask into the field.
  it("is never filled with the stored secret's mask", () => {
    const page = readFileSync(new URL("../src/app/webhooks/page.tsx", import.meta.url), "utf8");
    expect(page).not.toMatch(/setWebhookSecret\(webhookConfig/);
  });

  it("says that a secret made on the first save is not shown, and how to read one", () => {
    const html = renderToStaticMarkup(createElement(WebhooksPage));
    expect(html).toContain("An endpoint saved with no secret gets one made for it, which is not shown: rotate it to read a new one.");
  });
});

describe("saving a typed secret after a rotation", () => {
  afterEach(() => vi.unstubAllGlobals());

  const saved = vi.fn(async () =>
    Response.json({ endpoint_url: "https://receiver.example.test/hook", signing_secret_masked: "********0002", events: {} }));

  it("stops showing the rotated secret, which no longer signs", async () => {
    vi.stubGlobal("fetch", saved);
    const actual = (await vi.importActual<typeof import("@/stores/webhook-store")>("@/stores/webhook-store")).useWebhookStore;
    actual.setState({ revealedSecret: "whsec_test_rotated_value_0001" });
    await actual.getState().saveConfig(webhookSettings("https://receiver.example.test/hook", {}, "typed-secret-0002"));
    expect(actual.getState().revealedSecret).toBeNull();
  });

  it("keeps the rotated secret when no secret was typed", async () => {
    vi.stubGlobal("fetch", saved);
    const actual = (await vi.importActual<typeof import("@/stores/webhook-store")>("@/stores/webhook-store")).useWebhookStore;
    actual.setState({ revealedSecret: "whsec_test_rotated_value_0001" });
    await actual.getState().saveConfig(webhookSettings("https://receiver.example.test/hook", {}, ""));
    expect(actual.getState().revealedSecret).toBe("whsec_test_rotated_value_0001");
  });
});
