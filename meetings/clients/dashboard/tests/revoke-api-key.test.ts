import { afterEach, describe, expect, it, vi } from "vitest";
import { revokeApiKey } from "@/lib/api-keys";

const key = { id: "41", name: "Production Bot Key" };

describe("revoking an API key", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("asks first, naming the key, and sends nothing when the person cancels", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const confirm = vi.fn((_question: string) => false);
    expect(await revokeApiKey(key, confirm)).toBe("kept");
    expect(confirm).toHaveBeenCalledOnce();
    expect(confirm.mock.calls[0][0]).toContain('"Production Bot Key"');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("revokes once the person confirms", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await revokeApiKey(key, () => true)).toBe("revoked");
    expect(fetchMock).toHaveBeenCalledWith("/api/profile/keys/41", { method: "DELETE" });
  });

  it("reports a refused revoke", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 500 })));
    await expect(revokeApiKey(key, () => true)).rejects.toThrow("Failed to revoke key");
  });
});
