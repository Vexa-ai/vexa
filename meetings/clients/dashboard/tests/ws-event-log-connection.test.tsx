import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { WsEventLog } from "@/components/meetings/ws-event-log";

const log = (wsConnected: boolean, wsConnecting = false) =>
  renderToStaticMarkup(createElement(WsEventLog, {
    status: "active", platform: "google_meet", nativeId: "abc-defg-hij", wsConnected, wsConnecting, segmentCount: 0,
  }));

describe("the API view's WebSocket log", () => {
  it("shows no connect or subscribe while the socket is down", () => {
    const html = log(false);
    expect(html).not.toContain(">connect<");
    expect(html).not.toContain(">subscribe<");
    expect(html).not.toContain(">subscribed<");
  });

  it("shows the connect while the socket opens, and the subscribe once it is open", () => {
    expect(log(false, true)).toContain(">connect<");
    expect(log(false, true)).not.toContain(">subscribe<");
    expect(log(true)).toContain(">subscribe<");
  });

  it("is titled as example events", () => {
    expect(log(true)).toContain("Example events · ");
  });
});
