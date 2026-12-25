import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const runtime = vi.hoisted(() => ({ config: null as null | { publicApiUrl?: string } }));

vi.mock("@/hooks/use-runtime-config", () => ({
  useRuntimeConfig: () => ({ config: runtime.config, isLoading: false, error: null }),
}));

import {
  apiAddress,
  RestRecordingsPreview,
  RestTranscriptsPreview,
  WsEventLog,
} from "@/components/meetings/ws-event-log";

function renderAll(): string {
  return [
    renderToStaticMarkup(
      createElement(WsEventLog, {
        status: "active",
        platform: "google_meet",
        nativeId: "abc-defg-hij",
        wsConnected: true,
        wsConnecting: false,
        segmentCount: 0,
      }),
    ),
    renderToStaticMarkup(
      createElement(RestTranscriptsPreview, { platform: "google_meet", nativeId: "abc-defg-hij", segmentCount: 0 }),
    ),
    renderToStaticMarkup(createElement(RestRecordingsPreview, { platform: "google_meet", nativeId: "abc-defg-hij" })),
  ].join("\n");
}

describe("the API address of the copyable commands", () => {
  it.each([
    ["https://api.example.com", "https://api.example.com", "wss://api.example.com", "api.example.com"],
    ["https://api.example.com/", "https://api.example.com", "wss://api.example.com", "api.example.com"],
    ["http://vexa.example.com:8056", "http://vexa.example.com:8056", "ws://vexa.example.com:8056", "vexa.example.com:8056"],
  ])("from %s is %s, with the socket at %s", (given, http, ws, host) => {
    expect(apiAddress(given)).toEqual({ http, ws, host });
  });

  it.each([[undefined], [null], [""], ["  "]])("is the placeholder when the deployment declares none (%s)", (given) => {
    expect(apiAddress(given)).toEqual({
      http: "https://your-api-address",
      ws: "wss://your-api-address",
      host: "your-api-address",
    });
  });
});

describe("the meeting page's commands", () => {
  beforeEach(() => {
    runtime.config = null;
  });

  it("use the public address of the runtime config over https", () => {
    runtime.config = { publicApiUrl: "https://api.example.com" };
    const page = renderAll();
    expect(page).toContain("wss://api.example.com/ws");
    expect(page).toContain("https://api.example.com/transcripts/google_meet/abc-defg-hij");
    expect(page).toContain("https://api.example.com/recordings");
    expect(page).not.toContain("your-api-address");
  });

  it("use the public address of the runtime config over http", () => {
    runtime.config = { publicApiUrl: "http://vexa.example.com:8056" };
    const page = renderAll();
    expect(page).toContain("ws://vexa.example.com:8056/ws");
    expect(page).not.toContain("wss://");
    expect(page).toContain("http://vexa.example.com:8056/transcripts/google_meet/abc-defg-hij");
    expect(page).not.toContain("your-api-address");
  });

  it("show the placeholder when the runtime config has no public address", () => {
    runtime.config = { publicApiUrl: "" };
    const page = renderAll();
    expect(page).toContain("wss://your-api-address/ws");
    expect(page).toContain("https://your-api-address/transcripts/google_meet/abc-defg-hij");
  });

  it("show the placeholder before the runtime config has loaded", () => {
    expect(renderAll()).toContain("https://your-api-address/recordings");
  });
});

describe("the event log of a bot that asks for help", () => {
  it("shows the steps it has passed, up to joining", () => {
    const html = renderToStaticMarkup(
      createElement(WsEventLog, {
        status: "needs_help",
        platform: "google_meet",
        nativeId: "abc-defg-hij",
        wsConnected: true,
        wsConnecting: false,
        segmentCount: 0,
      }),
    );
    expect(html).toContain("requested");
    expect(html).toContain("joining");
    expect(html).not.toContain("awaiting_admission");
  });
});
