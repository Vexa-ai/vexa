// Rotating the signing secret does not give the form a new address or new events to take.
import { afterEach, describe, expect, it, vi } from "vitest";
import { useWebhookStore } from "@/stores/webhook-store";
import { storedDestinationKey } from "@/lib/webhook-form";

const stored = {
  endpoint_url: "https://receiver.example.test/hook",
  signing_secret_masked: "whsec_••••old1",
  events: { "meeting.completed": true, "bot.failed": false },
};

describe("the webhook form after a secret rotation", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sees the same stored address and events, so unsaved edits stay", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ signing_secret: "whsec_test_rotated_0002", signing_secret_masked: "********0002" })));
    useWebhookStore.setState({ config: stored });
    const before = storedDestinationKey(useWebhookStore.getState().config);

    await useWebhookStore.getState().rotateSecret();

    const after = useWebhookStore.getState().config;
    expect(after).not.toBe(stored);
    expect(storedDestinationKey(after)).toBe(before);
  });

  it("sees a changed address or event as new", () => {
    const base = storedDestinationKey(stored);
    expect(storedDestinationKey({ ...stored, endpoint_url: "https://other.example.test/hook" })).not.toBe(base);
    expect(storedDestinationKey({ ...stored, events: { ...stored.events, "bot.failed": true } })).not.toBe(base);
    expect(storedDestinationKey(null)).toBeNull();
  });
});
