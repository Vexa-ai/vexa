import { describe, expect, it } from "vitest";
import { ConnectionError } from "livekit-client";
import { CONNECT_TRIES, openConnection, whyNotConnected } from "@/hooks/use-call";

const timedOut = () => ConnectionError.internal("could not establish pc connection");
const refused = (message: string, status = 403) => ConnectionError.notAllowed(message, status);

/** Rooms whose connect fails with the given errors in turn, then succeeds. It counts the connects and keeps each try's
 * room. */
function connects(...errors: unknown[]) {
  const made = { calls: 0, rooms: [] as object[], tries: [] as number[] };
  const connect = (tried: number) => {
    const room = {
      connect: async () => {
        const error = errors[made.calls++];
        if (error) throw error;
      },
    };
    made.rooms.push(room);
    made.tries.push(tried);
    return room;
  };
  return { made, connect };
}

describe("why a connection to the call did not open", () => {
  it("a refusal by the server is a refusal", () => {
    expect(whyNotConnected(refused("invalid token"))).toBe("refused");
    expect(whyNotConnected(refused("permissions denied", 401))).toBe("refused");
  });
  it("a connection that never opened is a failure", () => {
    expect(whyNotConnected(timedOut())).toBe("failed");
    expect(whyNotConnected(ConnectionError.serverUnreachable("unreachable"))).toBe("failed");
    expect(whyNotConnected(ConnectionError.timeout("timed out"))).toBe("failed");
    expect(whyNotConnected(new Error("anything"))).toBe("failed");
  });
});

describe("opening the connection", () => {
  const always = () => true;

  it("gets in at the first try", async () => {
    const { made, connect } = connects();
    expect(await openConnection(connect, always)).toBe("in");
    expect(made.calls).toBe(1);
  });
  it("tries once more on a fresh connection when the first one does not open", async () => {
    const { made, connect } = connects(timedOut());
    expect(await openConnection(connect, always)).toBe("in");
    expect(made.calls).toBe(2);
  });
  it("gives the second try a room of its own", async () => {
    const { made, connect } = connects(timedOut());
    await openConnection(connect, always);
    expect(made.tries).toEqual([1, 2]);
    expect(made.rooms).toHaveLength(2);
    expect(made.rooms[0]).not.toBe(made.rooms[1]);
  });
  it("says the connection was lost when every try failed", async () => {
    const { made, connect } = connects(...Array.from({ length: CONNECT_TRIES }, timedOut));
    expect(await openConnection(connect, always)).toBe("lost");
    expect(made.calls).toBe(CONNECT_TRIES);
  });
  it("does not try again when the server refused the person", async () => {
    const { made, connect } = connects(refused("invalid token"));
    expect(await openConnection(connect, always)).toBe("lost");
    expect(made.calls).toBe(1);
  });
  it("stops when the page no longer wants the call", async () => {
    let wanted = true;
    const { made, connect } = connects(timedOut());
    const failing = (tried: number) => {
      wanted = false;
      return connect(tried);
    };
    expect(await openConnection(failing, () => wanted)).toBeNull();
    expect(made.calls).toBe(1);
  });
});
