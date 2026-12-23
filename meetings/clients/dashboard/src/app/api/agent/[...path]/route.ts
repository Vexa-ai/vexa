import { NextRequest } from "next/server";
import { cookies } from "next/headers";
import { getAuthenticatedUserId } from "@/lib/auth-utils";
import { getAuthCookieName } from "@/lib/auth-cookies";

const AGENT_API_URL = process.env.AGENT_API_URL || "http://localhost:8100";
// Service-to-service token — must match BOT_API_TOKEN in the agent-api container
const AGENT_API_TOKEN = process.env.AGENT_API_TOKEN || "";

async function getUserToken(): Promise<string> {
  const cookieStore = await cookies();
  return cookieStore.get(getAuthCookieName())?.value || "";
}

async function safeJsonResponse(resp: globalThis.Response): Promise<Response> {
  const text = await resp.text();
  try {
    return Response.json(JSON.parse(text), { status: resp.status });
  } catch {
    return new Response(text, {
      status: resp.status,
      headers: { "Content-Type": resp.headers.get("content-type") || "text/plain" },
    });
  }
}

type Context = { params: Promise<{ path: string[] }> };

function refuse(status: number, error: string): Response {
  return Response.json({ error }, { status });
}

/**
 * Forward a request to the agent API as the signed-in user.
 *
 * The agent API takes the user from `user_id`, in the query or in a JSON body.
 * Both are filled in here from the session. A request may still name the
 * signed-in user itself; one that names anybody else is refused.
 */
async function forward(req: NextRequest, context: Context, method: string): Promise<Response> {
  const userId = await getAuthenticatedUserId();
  if (!userId) return refuse(401, "Not authenticated");
  const isOtherUser = (named: unknown) =>
    named !== undefined && named !== null && !(["string", "number"].includes(typeof named) && String(named) === userId);

  const { path } = await context.params;
  if (path.some((segment) => segment === "." || segment === ".." || /[\\/]/.test(segment))) {
    return refuse(400, "Invalid path");
  }

  const query = new URL(req.url).searchParams;
  if (query.getAll("user_id").some(isOtherUser)) {
    return refuse(403, "user_id is not the signed-in user");
  }
  query.set("user_id", userId);

  const isChat = method === "POST" && path.join("/") === "chat";
  const rawBody = method === "GET" ? "" : await req.text();
  let body: string | undefined;
  if (rawBody || isChat) {
    let fields: unknown;
    try {
      fields = JSON.parse(rawBody);
    } catch {
      return refuse(400, "The request body must be JSON");
    }
    if (typeof fields !== "object" || fields === null || Array.isArray(fields)) {
      return refuse(400, "The request body must be a JSON object");
    }
    if (isOtherUser((fields as { user_id?: unknown }).user_id)) {
      return refuse(403, "user_id is not the signed-in user");
    }
    body = JSON.stringify({
      ...fields,
      user_id: userId,
      // The agent API passes this to the container for vexa CLI calls.
      ...(isChat ? { bot_token: await getUserToken() } : {}),
    });
  }

  const target = `${AGENT_API_URL}/api/${path.map(encodeURIComponent).join("/")}?${query}`;
  const resp = await fetch(target, {
    method,
    headers: { "Content-Type": "application/json", "X-API-Key": AGENT_API_TOKEN },
    body,
  });
  if (!isChat) return safeJsonResponse(resp);

  return new Response(resp.body, {
    status: resp.status,
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
    },
  });
}

export async function GET(req: NextRequest, context: Context) {
  return forward(req, context, "GET");
}

export async function POST(req: NextRequest, context: Context) {
  return forward(req, context, "POST");
}

export async function PUT(req: NextRequest, context: Context) {
  return forward(req, context, "PUT");
}

export async function DELETE(req: NextRequest, context: Context) {
  return forward(req, context, "DELETE");
}
