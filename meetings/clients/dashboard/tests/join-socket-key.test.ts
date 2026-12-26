import { afterEach, describe, expect, it, vi } from "vitest";
import { socketAddress } from "@/hooks/use-vexa-websocket";
import { useAuthStore } from "@/stores/auth-store";

const config = (authToken: string | null) =>
  vi.fn(async () => Response.json({ wsUrl: "wss://api.example.test/ws", authToken }));

describe("the join page socket's key", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    useAuthStore.setState({ token: null });
  });

  it("is the key of the person signed in at each connect, not the first one's", async () => {
    vi.stubGlobal("fetch", config("vxa_user_first_person"));
    expect((await socketAddress()).authToken).toBe("vxa_user_first_person");

    vi.stubGlobal("fetch", config("vxa_user_second_person"));
    expect(await socketAddress()).toEqual({ wsUrl: "wss://api.example.test/ws", authToken: "vxa_user_second_person" });
  });

  it("is never a key this browser kept from an earlier sign-in", async () => {
    useAuthStore.setState({ token: "vxa_user_kept_from_earlier" });
    vi.stubGlobal("fetch", config("vxa_user_signed_in_now"));
    expect((await socketAddress()).authToken).toBe("vxa_user_signed_in_now");
    vi.stubGlobal("fetch", config(null));
    expect((await socketAddress()).authToken).toBeNull();
  });
});
