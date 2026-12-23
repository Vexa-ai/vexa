import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";

import { TokensPanel } from "../tokens";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

/** Every sign-in makes a credential; the list a person reads holds the keys they made (#1868). */
describe("API tokens panel", () => {
  it("keeps signed-in browsers apart from the person's own keys, still revocable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ tokens: [
      { id: 1, scopes: ["bot"], name: "ci", sign_in: false },
      { id: 2, scopes: ["bot"], name: "terminal-login", sign_in: true },
      { id: 3, scopes: ["bot"], name: "terminal-login", sign_in: true },
    ] })));
    render(<TokensPanel />);
    const group = (await screen.findByText("Signed-in browsers (2)")).closest("details")!;
    expect(group.open).toBe(false);
    expect(within(group).getAllByTitle("Revoke token")).toHaveLength(2);
    expect(within(group).queryByText("ci")).toBeNull();
    expect(screen.getByText("ci")).toBeTruthy();
    expect(screen.queryByText("terminal-login")).toBeNull();
  });
});
