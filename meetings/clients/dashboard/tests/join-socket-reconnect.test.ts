import { describe, expect, it } from "vitest";
import { reconnectDelay } from "@/hooks/use-vexa-websocket";

describe("the join page socket after it closed", () => {
  it("does not connect again when the gateway refused the key or its scope", () => {
    expect(reconnectDelay(4401, 0)).toBeNull();
    expect(reconnectDelay(4403, 0)).toBeNull();
    expect(reconnectDelay(1000, 0)).toBeNull();
  });

  it("waits longer after each failed attempt, up to a minute", () => {
    const top = () => 1;
    expect([0, 1, 2, 3, 4, 5, 10].map((attempt) => reconnectDelay(1006, attempt, top))).toEqual([
      3000, 6000, 12000, 24000, 48000, 60000, 60000,
    ]);
  });

  it("spreads the wait at random over its upper half", () => {
    expect(reconnectDelay(1006, 2, () => 0)).toBe(6000);
    expect(reconnectDelay(1006, 2, () => 0.5)).toBe(9000);
  });
});
