import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { createServer, type IncomingMessage } from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { openLiveSocket } from "@/lib/live-socket";

const KEY = "vxa_user_0123456789abcdefABCDEF";

/** What a server is asked when the page opens its socket, and what the page is answered. */
async function opened(key: string | null) {
  let asked!: IncomingMessage;
  const server = createServer();
  server.on("upgrade", (request, socket) => {
    asked = request;
    const accept = createHash("sha1")
      .update(request.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
      .digest("base64");
    const names = request.headers["sec-websocket-protocol"] ? "Sec-WebSocket-Protocol: vexa.v1\r\n" : "";
    socket.write(
      `HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n${names}\r\n`
    );
    socket.on("error", () => {}).on("data", () => socket.end());
  });
  await new Promise<void>((ready) => server.listen(0, "127.0.0.1", ready));
  const page = openLiveSocket(`ws://127.0.0.1:${(server.address() as AddressInfo).port}/ws`, key);
  await new Promise((ready, failed) => {
    page.onopen = ready;
    page.onerror = failed;
  });
  const answer = { url: asked.url, protocols: asked.headers["sec-websocket-protocol"], page: page.url, protocol: page.protocol };
  page.close();
  server.close();
  return answer;
}

describe("the live socket", () => {
  it("names the key in the list of subprotocols and never in the address", async () => {
    const answer = await opened(KEY);
    expect(answer.protocols?.split(/,\s*/)).toEqual(["vexa.v1", `vexa.key.${KEY}`]);
    expect(answer.url).toBe("/ws");
    expect(answer.page).not.toContain(KEY);
    expect(answer.protocol).toBe("vexa.v1");
  });

  it("opens without a key when nobody is signed in", async () => {
    expect((await opened(null)).protocols).toBeUndefined();
  });

  it("is opened in this one place, and no page writes a key into an address", () => {
    const src = path.resolve(__dirname, "../src");
    const files = readdirSync(src, { recursive: true, encoding: "utf8" }).filter((f) => /\.tsx?$/.test(f));
    const having = (text: RegExp) => files.filter((f) => text.test(readFileSync(path.join(src, f), "utf8")));
    expect(having(/new WebSocket\(/)).toEqual(["lib/live-socket.ts"]);
    expect(having(/[?&]api_key=|api_key=\$/)).toEqual([]);
  });
});
