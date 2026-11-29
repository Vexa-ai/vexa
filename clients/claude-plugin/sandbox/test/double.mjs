// A double of the brain's /mcp (core/api/server.py H.mcp + core/api/mcp.py handle, at cb96e05c), for tests with no brain running.
// It answers as the real one does where the sandbox depends on it:
//   - POST JSON-RPC, a plain JSON answer per POST; anything else 405;
//   - a bearer it doesn't know, or one marked ended: 401 with the same error text and a WWW-Authenticate Bearer challenge;
//   - tools/list: the brain's own tool declarations (fixtures/upstream-tools.json);
//   - whoami: {caller, node, groups, space}; test_account_* from a test token: refused 403 with the core's text (signin.owner_cred);
//   - every other tool: an echo of its name and arguments, as a result the way mcp.result shapes one.
// It records every request (method, headers, body) so tests can check what the sandbox sent.
import { createServer } from "node:http";
import { readFileSync } from "node:fs";

export const UPSTREAM_TOOLS = JSON.parse(readFileSync(new URL("./fixtures/upstream-tools.json", import.meta.url), "utf8")).tools;
const OWNER_CRED_REFUSAL = "test accounts are made from your own sign-in: your browser session or your connector token (never a test " +
  "account's credential, never a signed bearer)";
const result = (obj, err = false) => ({ content: [{ type: "text", text: JSON.stringify(obj) }], structuredContent: obj, isError: err });

// tokens: { "<bearer>": { person, test: true|false, ended: false } }
export async function startDouble(tokens) {
  const seen = [];
  const srv = createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      seen.push({ method: req.method, url: req.url, headers: { ...req.headers }, body });
      const send = (status, obj, headers = {}) => {
        res.writeHead(status, { "Content-Type": "application/json", ...headers });
        res.end(obj === undefined ? "" : JSON.stringify(obj));
      };
      if (req.url !== "/mcp") return send(404, { error: "no such call" });
      if (req.method !== "POST") return send(405, { error: "POST JSON-RPC to /mcp, or GET with Accept: text/event-stream" }, { Allow: "GET, POST" });
      const h = req.headers.authorization || "";
      const t = h.startsWith("Bearer vxa.") ? tokens[h.slice(7).trim()] : null;
      if (!t || t.ended) {
        return send(401, { error: "the connector token is not valid, expired or no longer admitted" },
          { "WWW-Authenticate": `Bearer resource_metadata="http://127.0.0.1/api/oauth/protected-resource", scope="brain"${h ? ', error="invalid_token"' : ""}` });
      }
      let msg;
      try { msg = JSON.parse(body); } catch { return send(400, { error: "the body is not JSON" }); }
      const { id, method, params = {} } = msg;
      if (id === undefined || id === null) return send(202);
      const ok = (r) => send(200, { jsonrpc: "2.0", id, result: r });
      if (method === "initialize") return ok({ protocolVersion: "2025-06-18", capabilities: { tools: { listChanged: true } }, serverInfo: { name: "brain-api", version: "double" } });
      if (method === "ping") return ok({});
      if (method === "tools/list") return ok({ tools: UPSTREAM_TOOLS });
      if (method === "tools/call") {
        const name = params.name;
        if (name === "whoami") return ok(result({ caller: t.person, node: { body: { kind: "Person" }, rev: 1 }, groups: [], space: [] }));
        if (/^test_account/.test(name) && t.test) return ok(result({ status: 403, error: OWNER_CRED_REFUSAL }, true));
        if (!UPSTREAM_TOOLS.some((x) => x.name === name)) return ok(result({ status: 404, error: "no such tool" }, true));
        return ok(result({ tool: name, arguments: params.arguments || {}, as: t.person }));
      }
      return send(200, { jsonrpc: "2.0", id, error: { code: -32601, message: `method not found: ${method}` } });
    });
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${srv.address().port}/mcp`;
  return { url, seen, tokens, close: () => new Promise((r) => srv.close(r)) };
}
