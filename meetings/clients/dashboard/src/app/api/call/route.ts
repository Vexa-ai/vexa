import { NextRequest, NextResponse } from "next/server";
import { GUEST_DOORS, ROOM, type GuestDoor } from "@/lib/call/doors";
import { refuseOtherOrigin } from "@/lib/same-origin";

export const dynamic = "force-dynamic";

const MAX_BODY = 4096;

const answer = (body: object, status: number) =>
  NextResponse.json(body, { status, headers: { "Cache-Control": "no-store" } });

/**
 * A guest's requests about one call, passed to the gateway with no key and no cookie. The body names the call and
 * the step and carries the proof the service checks: the link's secret, or the guest's seat.
 */
export async function POST(request: NextRequest): Promise<NextResponse> {
  const refused = refuseOtherOrigin(request.headers);
  if (refused) return refused;
  const gateway = process.env.VEXA_API_URL;
  if (!gateway) return answer({ error: "VEXA_API_URL is required" }, 500);

  const text = await request.text();
  if (text.length > MAX_BODY) return answer({ error: "The request is too large." }, 413);
  let body: Record<string, unknown> | null = null;
  try {
    body = JSON.parse(text);
  } catch {
    // answered below
  }
  const { room, door, ...proof } = body ?? {};
  if (typeof room !== "string" || !ROOM.test(room) || !GUEST_DOORS.includes(door as GuestDoor)) {
    return answer({ detail: { error: "no_such_call", message: "This call has ended, or the link is not valid." } }, 404);
  }
  try {
    const response = await fetch(`${gateway.replace(/\/+$/, "")}/calls/${room}/${door}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(proof),
      cache: "no-store",
      signal: AbortSignal.timeout(15_000),
    });
    return answer(await response.json(), response.status);
  } catch {
    return answer({ error: "The server does not answer. Try again." }, 502);
  }
}
