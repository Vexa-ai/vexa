import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeAll, describe, expect, it, vi } from "vitest";

const transport = vi.hoisted(() => ({ options: [] as Array<{ api?: string }> }));
vi.mock("ai", () => ({
  DefaultChatTransport: class {
    constructor(options: { api?: string }) { transport.options.push(options); }
  },
}));
vi.mock("@ai-sdk/react", () => ({
  useChat: () => ({
    messages: [], status: "ready", error: undefined,
    setMessages: () => {}, sendMessage: () => {}, stop: () => {}, clearError: () => {},
  }),
}));

let AIChatPanel: typeof import("@/components/ai/ai-chat-panel").AIChatPanel;

beforeAll(async () => {
  // A dashboard served under a sub-path.
  vi.stubEnv("NEXT_PUBLIC_BASE_PATH", "/vexa");
  vi.resetModules();
  ({ AIChatPanel } = await import("@/components/ai/ai-chat-panel"));
});

describe("the AI chat panel", () => {
  it("posts its questions under the dashboard's base path", () => {
    renderToStaticMarkup(createElement(AIChatPanel, {}));
    expect(transport.options.map((o) => o.api)).toEqual(["/vexa/api/ai/chat"]);
  });
});
