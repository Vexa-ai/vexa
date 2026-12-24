import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";
import { getAuthCookieName } from "@/lib/auth-cookies";
import { resolveBrowserApiUrl } from "@/lib/browser-api-url";
import { featureOn } from "@/lib/transcription-run";

/**
 * Public configuration endpoint that exposes runtime environment variables to the client.
 * This solves the Next.js limitation where NEXT_PUBLIC_* vars are only available at build time.
 * Also returns the user's auth token for WebSocket authentication.
 */
export async function GET(request: NextRequest) {
  const apiUrl = process.env.VEXA_API_URL;
  if (!apiUrl) {
    return NextResponse.json(
      { error: "VEXA_API_URL is required; dashboard runtime config has no API SSOT" },
      { status: 500 }
    );
  }
  const decisionListenerUrl =
    process.env.NEXT_PUBLIC_DECISION_LISTENER_URL || "http://localhost:8765";
  const configuredPublicApiUrl =
    process.env.VEXA_PUBLIC_API_URL ||
    process.env.NEXT_PUBLIC_VEXA_API_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    "";

  const wsUrlFromHttpBase = (baseUrl: string) => {
    const trimmed = baseUrl.replace(/\/+$/, "");
    const wsProto = trimmed.startsWith("https://") ? "wss" : "ws";
    return `${wsProto}://${trimmed.replace(/^https?:\/\//, "")}/ws`;
  };

  const host = request.headers.get("x-forwarded-host") || request.headers.get("host")!;
  const requestProto = request.headers.get("x-forwarded-proto") === "https" ? "https" : "http";
  const { apiUrl: browserApiUrl, publicApiUrl } = resolveBrowserApiUrl({
    internalApiUrl: apiUrl,
    configuredPublicApiUrl,
    requestHost: host,
    requestProto,
    gatewayHostPort: process.env.API_GATEWAY_HOST_PORT,
  });

  // Browser-facing API config is the runtime SSOT. Next.js rewrites are a
  // same-origin fallback only: their target is compiled into the image, so they
  // cannot be the source of truth for portable Helm deployments.
  const appUrl = process.env.NEXT_PUBLIC_APP_URL;
  const proto = requestProto === 'https' ? 'wss' : 'ws';
  let wsUrl: string;
  if (publicApiUrl) {
    wsUrl = wsUrlFromHttpBase(publicApiUrl);
  } else if (appUrl && !appUrl.includes('localhost')) {
    wsUrl = wsUrlFromHttpBase(appUrl);
  } else {
    wsUrl = `${proto}://${host}/ws`;
  }

  // Auth token for WebSocket: the user's own, or none before login.
  const cookieStore = await cookies();
  const authToken = cookieStore.get(getAuthCookieName())?.value || null;

  // Get default bot name from environment (optional)
  const defaultBotName = process.env.DEFAULT_BOT_NAME || null;

  // Hosted mode flags (read at runtime, not build time)
  const hostedMode = process.env.NEXT_PUBLIC_HOSTED_MODE === "true";
  const webappUrl = process.env.NEXT_PUBLIC_WEBAPP_URL || "https://vexa.ai";

  // NOTE: PLATFORM_VERSION used to be read here and rendered by the version
  // chip as the product release. It was a hand-maintained Helm value, and it
  // drifted — staging displayed 0.12.18 while the cluster served 0.12.22-rc.3.
  // The version now comes from the deployment itself via /api/version, which
  // asks the gateway. Do not reintroduce a configured version string here.

  return NextResponse.json({
    wsUrl,
    apiUrl: browserApiUrl,
    publicApiUrl,
    decisionListenerUrl,
    authToken: authToken || null,
    defaultBotName,
    hostedMode,
    webappUrl,
    canTranscribe: featureOn("recording_transcribe", process.env.VEXA_FEATURES),
    // meeting-api serves a second transcription only with both on.
    canRetranscribe: ["recording_transcribe", "recording_retranscribe"].every((name) =>
      featureOn(name, process.env.VEXA_FEATURES)
    ),
    botAccounts: featureOn("browser_bots", process.env.VEXA_FEATURES),
  });
}
