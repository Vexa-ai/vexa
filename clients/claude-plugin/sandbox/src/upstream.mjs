// The one outbound call: a JSON-RPC POST to the brain's /mcp with the test bearer (contract brain-mcp, README.md).
// The brain answers each POST with plain JSON (core/api/mcp.py: Streamable HTTP, protocol 2025-06-18, no SSE);
// an SSE-framed answer is read too, for a server that frames it. No other header, cookie or credential is sent.
export const PROTOCOL = "2025-06-18";
export const TIMEOUT_MS = 60_000;

export class UpstreamError extends Error {
  constructor(code, message, status) { super(message); this.code = code; this.status = status; }
}

let seq = 0;

export async function rpc(sb, method, params, { fetchImpl = globalThis.fetch, timeoutMs = TIMEOUT_MS } = {}) {
  const id = `sbx-${++seq}`;
  let res;
  try {
    res = await fetchImpl(sb.mcp, {
      method: "POST",
      redirect: "error",                       // the bearer never follows a redirect to another place
      signal: AbortSignal.timeout(timeoutMs),
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL,
        "Authorization": `Bearer ${sb.token}`,
      },
      body: JSON.stringify({ jsonrpc: "2.0", id, method, params }),
    });
  } catch (e) {
    throw new UpstreamError("unreachable", `The brain did not answer (${e && e.name === "TimeoutError" ? "timed out" : "unreachable"}).`);
  }
  if (res.status === 401) throw new UpstreamError("token-ended", "The brain refused the test token: it expired or was ended.", 401);
  const text = await res.text();
  if (!res.ok) throw new UpstreamError("refused", `The brain answered ${res.status}.`, res.status);
  const msg = parse(res.headers.get("content-type") || "", text, id);
  if (!msg) throw new UpstreamError("bad-answer", "The brain's answer was not JSON-RPC.", res.status);
  if (msg.error) throw new UpstreamError("rpc-error", `The brain answered an error: ${String(msg.error.message || msg.error.code).slice(0, 300)}`, res.status);
  return msg.result;
}

function parse(ctype, text, id) {
  const pick = (m) => (m && m.jsonrpc === "2.0" && m.id === id ? m : null);
  try {
    if (ctype.includes("text/event-stream")) {
      for (const line of text.split(/\r?\n/)) {
        if (!line.startsWith("data:")) continue;
        const m = pick(JSON.parse(line.slice(5)));
        if (m) return m;
      }
      return null;
    }
    const m = JSON.parse(text);
    return Array.isArray(m) ? m.map(pick).find(Boolean) || null : pick(m);
  } catch { return null; }
}
