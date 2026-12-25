import { describe, expect, it } from "vitest";
import { ConnectionError } from "livekit-client";
import { CONNECT_TRIES, openConnection, whyNotConnected } from "@/hooks/use-call";

const timedOut = () => ConnectionError.internal("could not establish pc connection");
const refused = (message: string, status = 403) => ConnectionError.notAllowed(message, status);

/** A connect that fails with the given errors in turn, then succeeds; it counts its calls. */
function connects(...errors: unknown[]) {
  const made = { calls: 0 };
  const connect = async () => {
    const error = errors[made.calls++];
    if (error) throw error;
  };
  return { made, connect };
}

describe("why a connection to the call did not open", () => {
  it("a full room is told as full", () => {
    expect(whyNotConnected(refused("max participants exceeded"))).toBe("full");
    expect(whyNotConnected(refused("room is full", 429))).toBe("full");
  });
  it("any other refusal by the server is a refusal", () => {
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
  it("says the connection was lost when every try failed", async () => {
    const { made, connect } = connects(...Array.from({ length: CONNECT_TRIES }, timedOut));
    expect(await openConnection(connect, always)).toBe("lost");
    expect(made.calls).toBe(CONNECT_TRIES);
  });
  it("does not try again into a full call, and says it is full", async () => {
    const { made, connect } = connects(refused("max participants exceeded"));
    expect(await openConnection(connect, always)).toBe("full");
    expect(made.calls).toBe(1);
  });
  it("does not try again when the server refused the person", async () => {
    const { made, connect } = connects(refused("invalid token"));
    expect(await openConnection(connect, always)).toBe("lost");
    expect(made.calls).toBe(1);
  });
  it("stops when the page no longer wants the call", async () => {
    let wanted = true;
    const { made, connect } = connects(timedOut());
    const failing = async () => {
      wanted = false;
      await connect();
    };
    expect(await openConnection(failing, () => wanted)).toBeNull();
    expect(made.calls).toBe(1);
  });
});
