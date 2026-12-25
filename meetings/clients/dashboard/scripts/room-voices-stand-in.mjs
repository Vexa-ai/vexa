// A stand-in for the server side of the room page, for its end-to-end test only (docs/room-voices.md, section 6).
//
// It answers what the page asks of Vexa's API: who is signed in, the person setting `in_person`, a voice note's start,
// its sound socket, the live text socket, the note's text and status, Stop, delete, and the voices routes of
// room-voices.v1. The words are real: every few seconds of sound go to a speech service (TRANSCRIBE_URL, the
// OpenAI-style `/v1/audio/transcriptions`). The voices are not: this stand-in does not listen to voices; it numbers
// the lines of an ended note in turn (1, 2, 1, 2, …), which is enough to show the page's labels and renaming.
// It keeps everything in memory and nothing of the sound once a piece is read.
//
//   TOKEN=… TRANSCRIBE_URL=http://speech:8000 TRANSCRIBE_TOKEN=… PORT=8000 node room-voices-stand-in.mjs
import http from "node:http";
import crypto from "node:crypto";

const env = process.env;
const PORT = Number(env.PORT || 8000);
const TOKEN = env.TOKEN || "";
// Without a key of its own it would take anyone's sound and pass it on to the speech service.
if (TOKEN.length < 16) { console.error("TOKEN of 16 characters or more is required"); process.exit(2); }
const USER = { user_id: 7, email: "room@example.test", name: "Room tester" };
const PIECE_SEC = Number(env.PIECE_SEC || 5);
const RATE = 16_000;

const settings = { in_person: "" };
const meetings = new Map(); // id -> meeting
let lastId = 0;
const live = new Set(); // live text sockets: { send, nativeIds:Set }

const now = () => new Date().toISOString();
const json = (res, status, body) => {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
};
const body = (req) => new Promise((done) => {
  const parts = [];
  req.on("data", (part) => parts.push(part));
  req.on("end", () => { try { done(JSON.parse(Buffer.concat(parts).toString() || "{}")); } catch { done({}); } });
});
const keyOf = (req) => req.headers["x-api-key"] || "";
const byNative = (native) => [...meetings.values()].find((m) => m.native === native && !m.deleted);

function raw(m) {
  return {
    id: m.id, platform: "voice_note", native_meeting_id: m.native, platform_specific_id: m.native, status: m.status,
    start_time: m.start, end_time: m.end, created_at: m.start, constructed_meeting_url: null,
    data: { ...m.data },
  };
}

/** The lines as readers get them: once voices are told apart, each line's speaker is «Voice N» or its given name. */
function lines(m) {
  if (m.voices?.state !== "done") return m.segments;
  return m.segments.map((s, i) => {
    const n = String((i % 2) + 1);
    return { ...s, speaker: m.voices.names[n] ?? `Voice ${n}` };
  });
}

function broadcast(m, message) {
  for (const sock of live) if (sock.nativeIds.has(m.native)) sock.send(JSON.stringify(message));
}

// ---- words ----------------------------------------------------------------------------------------------------

function wav(samples) {
  const out = Buffer.alloc(44 + samples.length * 2);
  out.write("RIFF", 0); out.writeUInt32LE(36 + samples.length * 2, 4); out.write("WAVEfmt ", 8);
  out.writeUInt32LE(16, 16); out.writeUInt16LE(1, 20); out.writeUInt16LE(1, 22); out.writeUInt32LE(RATE, 24);
  out.writeUInt32LE(RATE * 2, 28); out.writeUInt16LE(2, 32); out.writeUInt16LE(16, 34); out.write("data", 36);
  out.writeUInt32LE(samples.length * 2, 40);
  samples.forEach((v, i) => out.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(v * 32767))), 44 + i * 2));
  return out;
}

async function transcribe(m, samples, at) {
  if (!samples.length) return;
  const form = new FormData();
  form.append("file", new Blob([wav(samples)], { type: "audio/wav" }), "piece.wav");
  form.append("model", "whisper");
  form.append("language", "en");
  form.append("response_format", "verbose_json");
  try {
    const res = await fetch(`${env.TRANSCRIBE_URL}/v1/audio/transcriptions`, {
      method: "POST", body: form, headers: { Authorization: `Bearer ${env.TRANSCRIBE_TOKEN || ""}` },
    });
    if (!res.ok) { console.log(`speech answered ${res.status}`); return; }
    const answer = await res.json();
    const made = (answer.segments ?? []).filter((s) => s.text?.trim()).map((s) => ({
      segment_id: `${m.native}:${m.segments.length}:${crypto.randomUUID().slice(0, 8)}`,
      start: (at - m.startMs) / 1000 + s.start, end: (at - m.startMs) / 1000 + s.end, text: s.text.trim(),
      speaker: "Room", language: "en", completed: true,
      absolute_start_time: new Date(at + s.start * 1000).toISOString(),
      absolute_end_time: new Date(at + s.end * 1000).toISOString(), created_at: now(),
    }));
    m.segments.push(...made);
    if (made.length) broadcast(m, { type: "transcript", speaker: "Room", confirmed: made, pending: [] });
    console.log(`note ${m.id}: ${made.length} lines from ${(samples.length / RATE).toFixed(1)} s`);
  } catch (error) {
    console.log(`speech not reached: ${error}`);
  }
}

/** Reads the sound waiting for a note, a piece at a time, in order. */
function pump(m, all = false) {
  m.reading = (m.reading ?? Promise.resolve()).then(async () => {
    while (m.sound.length >= PIECE_SEC * RATE || (all && m.sound.length)) {
      const piece = m.sound.splice(0, PIECE_SEC * RATE);
      const at = m.soundAt;
      m.soundAt += (piece.length / RATE) * 1000;
      await transcribe(m, piece, at);
    }
  });
  return m.reading;
}

async function end(m, reason, stopRequested) {
  if (m.status !== "active") return;
  m.status = "stopping";
  m.data.stop_requested = stopRequested;
  await pump(m, true);
  m.status = "completed";
  m.end = now();
  m.data.completion_reason = reason;
  broadcast(m, { type: "meeting.status", payload: { status: "completed" } });
}

// ---- sockets (RFC 6455, enough for text and binary messages from a browser) -------------------------------------

function accept(req, socket, protocol) {
  const key = crypto.createHash("sha1").update(req.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest("base64");
  socket.write(["HTTP/1.1 101 Switching Protocols", "Upgrade: websocket", "Connection: Upgrade", `Sec-WebSocket-Accept: ${key}`,
    ...(protocol ? [`Sec-WebSocket-Protocol: ${protocol}`] : []), "", ""].join("\r\n"));
  let buffer = Buffer.alloc(0);
  const handlers = { message: () => {}, close: () => {} };
  const send = (data) => {
    const payload = Buffer.isBuffer(data) ? data : Buffer.from(data);
    const head = payload.length < 126 ? Buffer.from([0x81, payload.length])
      : payload.length < 65536 ? Buffer.from([0x81, 126, payload.length >> 8, payload.length & 255])
        : Buffer.concat([Buffer.from([0x81, 127]), (() => { const b = Buffer.alloc(8); b.writeBigUInt64BE(BigInt(payload.length)); return b; })()]);
    if (!socket.destroyed) socket.write(Buffer.concat([head, payload]));
  };
  socket.on("data", (chunk) => {
    buffer = Buffer.concat([buffer, chunk]);
    for (;;) {
      if (buffer.length < 2) return;
      const op = buffer[0] & 15;
      let len = buffer[1] & 127;
      let at = 2;
      if (len === 126) { if (buffer.length < 4) return; len = buffer.readUInt16BE(2); at = 4; }
      else if (len === 127) { if (buffer.length < 10) return; len = Number(buffer.readBigUInt64BE(2)); at = 10; }
      const masked = buffer[1] & 128;
      const mask = masked ? buffer.subarray(at, at + 4) : null;
      at += masked ? 4 : 0;
      if (buffer.length < at + len) return;
      const payload = Buffer.from(buffer.subarray(at, at + len));
      if (mask) for (let i = 0; i < payload.length; i++) payload[i] ^= mask[i % 4];
      buffer = buffer.subarray(at + len);
      if (op === 8) { socket.end(); return; }
      if (op === 9) { socket.write(Buffer.concat([Buffer.from([0x8a, payload.length]), payload])); continue; }
      if (op === 1) handlers.message(payload.toString(), false);
      else if (op === 2) handlers.message(payload, true);
    }
  });
  socket.on("close", () => handlers.close());
  socket.on("error", () => {});
  return { send, on: (name, fn) => { handlers[name] = fn; }, close: () => socket.end() };
}

function soundSocket(req, socket, native) {
  const m = byNative(native);
  if (!m || keyOf(req) !== TOKEN) { socket.end("HTTP/1.1 404 Not Found\r\n\r\n"); return; }
  const ws = accept(req, socket, null);
  if (m.status !== "active") { ws.send(JSON.stringify({ type: "error", error: "not_found" })); return; }
  ws.send(JSON.stringify({ type: "ready", received_sec: m.receivedFrames / 10, max_duration_sec: 1800 }));
  ws.on("message", (data, binary) => {
    if (binary) {
      const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
      if (m.soundAt === null) m.soundAt = view.getFloat64(4, true);
      for (let i = 12; i + 4 <= data.byteLength; i += 4) m.sound.push(view.getFloat32(i, true));
      m.receivedFrames++;
      void pump(m);
      return;
    }
    const message = JSON.parse(data);
    if (message.type === "ping") ws.send(JSON.stringify({ type: "pong" }));
    if (message.type === "stop") void end(m, "stopped", false).then(() => ws.send(JSON.stringify({ type: "stopped" })));
  });
}

function liveSocket(req, socket) {
  const protocols = String(req.headers["sec-websocket-protocol"] || "").split(",").map((p) => p.trim());
  const key = protocols.find((p) => p.startsWith("vexa.key."))?.slice("vexa.key.".length);
  if (key !== TOKEN) { socket.end("HTTP/1.1 401 Unauthorized\r\n\r\n"); return; }
  const ws = accept(req, socket, "vexa.v1");
  const sock = { send: ws.send, nativeIds: new Set() };
  live.add(sock);
  ws.on("close", () => live.delete(sock));
  ws.on("message", (data) => {
    const message = JSON.parse(data);
    if (message.action === "ping") ws.send(JSON.stringify({ type: "pong" }));
    if (message.action === "subscribe") {
      for (const { native_id: native } of message.meetings ?? []) sock.nativeIds.add(native);
      ws.send(JSON.stringify({ type: "subscribed", meetings: message.meetings }));
    }
  });
}

// ---- requests -------------------------------------------------------------------------------------------------

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://stand-in");
  const path = url.pathname;
  const method = req.method;
  if (path === "/health") return json(res, 200, { ok: true });
  if (keyOf(req) !== TOKEN) return json(res, 401, { detail: "Invalid API key" });
  let match;
  if (path === "/auth/me") return json(res, 200, { ...USER, scopes: ["bot", "tx"] });
  if (path === "/user/settings" && method === "GET") return json(res, 200, { settings: { ...settings } });
  if (path === "/user/settings" && method === "PUT") {
    const { setting, value } = await body(req);
    if (setting !== "in_person" || !["", "in-person.v1"].includes(value)) return json(res, 422, { detail: "refused" });
    settings.in_person = value;
    return json(res, 200, { changed: { in_person: value }, settings: { ...settings } });
  }
  if (path === "/bots" && method === "POST") {
    const asked = await body(req);
    if (asked.platform !== "voice_note") return json(res, 422, { detail: "stand-in: voice notes only" });
    const id = ++lastId;
    const m = { id, native: `vn-${crypto.randomBytes(6).toString("hex")}`, status: "active", start: now(), startMs: Date.now(), end: null, data: {},
      segments: [], sound: [], soundAt: null, receivedFrames: 0, voices: null, deleted: false };
    meetings.set(id, m);
    return json(res, 201, raw(m));
  }
  if (path === "/bots" && method === "GET") return json(res, 200, { meetings: [...meetings.values()].filter((m) => !m.deleted).map(raw).reverse(), has_more: false });
  if (path === "/bots/status") return json(res, 200, { running_bots: [] });
  if ((match = path.match(/^\/bots\/voice_note\/([^/]+)$/)) && method === "DELETE") {
    const m = byNative(match[1]);
    if (m) void end(m, "stopped", true);
    return json(res, 202, { status: "stopping" });
  }
  if ((match = path.match(/^\/meetings\/(\d+)$/)) && method === "GET") {
    const m = meetings.get(Number(match[1]));
    return m && !m.deleted ? json(res, 200, raw(m)) : json(res, 404, { detail: "Meeting not found" });
  }
  if ((match = path.match(/^\/transcripts\/by-id\/(\d+)$/)) || (match = path.match(/^\/transcripts\/voice_note\/([^/]+)$/))) {
    const m = /^\d+$/.test(match[1]) ? meetings.get(Number(match[1])) : byNative(match[1]);
    if (!m || m.deleted) return json(res, 404, { detail: "Meeting not found" });
    return json(res, 200, { ...raw(m), segments: lines(m), recordings: [], gaps: [] });
  }
  if ((match = path.match(/^\/meetings\/voice_note\/([^/]+)\/voices(?:\/([^/]+))?$/))) {
    const m = meetings.get(Number(url.searchParams.get("meeting_id")));
    const refuse = (status, reason) => json(res, status, { detail: { reason, message: reason } });
    if (!m || m.deleted || m.native !== match[1]) return refuse(404, "not_found");
    if (method === "DELETE" && !match[2]) {
      m.voices = { state: "withdrawn", names: {} };
      return json(res, 200, { voices: m.voices, lines_restored: m.segments.length });
    }
    if (method === "POST" && !match[2]) {
      if (settings.in_person !== "in-person.v1") return refuse(409, "switch_off");
      if (m.status !== "completed") return refuse(409, "not_completed");
      if (m.voices?.state === "withdrawn") return refuse(409, "withdrawn");
      if (!m.segments.length) return refuse(409, "no_segments");
      // Not a listener: the stand-in numbers the lines in turn, so the page has two voices to show and rename.
      const count = Math.min(2, m.segments.length);
      m.voices = { state: "done", names: m.voices?.names ?? {}, voices: count };
      return json(res, 200, { meeting_id: m.id, voices: count, lines_labelled: m.segments.length, two_at_once: 0, beta: true });
    }
    if (method === "PUT" && match[2]) {
      if (m.voices?.state !== "done") return refuse(409, "not_done");
      const { name } = await body(req);
      const clean = typeof name === "string" ? name.trim() : "";
      if (clean.length > 64) return refuse(422, "bad_name");
      if (clean) m.voices.names[match[2]] = clean; else delete m.voices.names[match[2]];
      return json(res, 200, { voices: m.voices });
    }
  }
  if ((match = path.match(/^\/meetings\/voice_note\/([^/]+)$/)) && method === "PATCH") {
    const m = meetings.get(Number(url.searchParams.get("meeting_id")));
    if (!m || m.deleted) return json(res, 404, { detail: "Meeting not found" });
    const { data } = await body(req);
    if (typeof data?.name === "string") m.data.name = data.name.slice(0, 200);
    return json(res, 200, raw(m));
  }
  if ((match = path.match(/^\/meetings\/voice_note\/([^/]+)$/)) && method === "DELETE") {
    const m = meetings.get(Number(url.searchParams.get("meeting_id")));
    if (!m || m.deleted) return json(res, 404, { detail: "Meeting not found" });
    if (m.status === "active" || m.status === "stopping") return json(res, 409, { detail: "still running" });
    m.deleted = true;
    m.segments = [];
    return json(res, 200, { deleted: true });
  }
  return json(res, 404, { detail: `stand-in has no ${method} ${path}` });
});

server.on("upgrade", (req, socket) => {
  const path = new URL(req.url, "http://stand-in").pathname;
  const sound = path.match(/^\/voice-notes\/([^/]+)\/stream$/);
  if (sound) return soundSocket(req, socket, decodeURIComponent(sound[1]));
  if (path === "/ws") return liveSocket(req, socket);
  socket.end("HTTP/1.1 404 Not Found\r\n\r\n");
});

server.listen(PORT, () => console.log(`stand-in on ${PORT}`));
