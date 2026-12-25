import { afterEach, describe, expect, it, vi } from "vitest";
import { useWebhookStore } from "@/stores/webhook-store";

const ROTATED = "whsec_test_rotated_value_0001";

describe("rotating the webhook signing secret", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("keeps the new secret in the clear for the page to show once", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ signing_secret: ROTATED, signing_secret_masked: "********0001" })));
    useWebhookStore.setState({
      config: { endpoint_url: "https://receiver.example.test/hook", signing_secret_masked: "whsec_••••old1", events: {} },
    });
    await useWebhookStore.getState().rotateSecret();
    expect(useWebhookStore.getState().revealedSecret).toBe(ROTATED);
    expect(useWebhookStore.getState().config?.signing_secret_masked).not.toContain(ROTATED);
    useWebhookStore.getState().clearRevealedSecret();
    expect(useWebhookStore.getState().revealedSecret).toBeNull();
  });
});
