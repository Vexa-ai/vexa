// Mails a sign-in link; with no mail relay set it signs in at once where VEXA_ALLOW_DIRECT_LOGIN allows it.
import { NextRequest, NextResponse } from "next/server";
import { registrationRefusal } from "@/lib/registration";
import { findUserByEmail, createUser, createUserToken } from "@/lib/vexa-admin-api";
import { cookies } from "next/headers";
import { getAuthCookieName, getUserInfoCookieName } from "@/lib/auth-cookies";
import { isValidEmailFormat } from "@/lib/email-format";
import { JWT_SECRET_NOT_CONFIGURED } from "@/lib/jwt-secret";
import { refuseOtherOrigin } from "@/lib/same-origin";
import { clientAddressOf } from "@/lib/sign-in-link/client-address";
import { startDelivery } from "@/lib/sign-in-link/delivery";
import { takeLinkRequest } from "@/lib/sign-in-link/rate-limit";
import {
  BROWSER_COOKIE, KNOWN_COOKIE, browserCookieOptions, browserValue, knowsBrowser, mintForBrowser,
} from "@/lib/sign-in-link/token";
import { smtpSettings } from "@/lib/smtp-settings";

function isDirectLoginAllowed(_request: NextRequest): boolean {
  const raw = (process.env.VEXA_ALLOW_DIRECT_LOGIN || "").toLowerCase();
  return ["1", "true", "yes"].includes(raw);
}

/**
 * Direct login - authenticate user without email verification
 * Used when SMTP is not configured
 */
function isSecureRequest(): boolean {
  // Secure cookies only on HTTPS. NODE_ENV=production is always true in Next.js
  // production builds, even when serving over HTTP (self-hosted).
  return process.env.NEXTAUTH_URL?.startsWith("https://") ||
         process.env.DASHBOARD_URL?.startsWith("https://") ||
         false;
}

async function handleDirectLogin(email: string): Promise<NextResponse> {
  // Find or create user
  const findResult = await findUserByEmail(email);

  let user;
  let isNewUser = false;

  if (findResult.success && findResult.data) {
    user = findResult.data;
  } else if (findResult.error?.code === "NOT_FOUND") {
    // Check registration restrictions
    const refusal = await registrationRefusal(email);

    if (refusal) {
      return NextResponse.json(
        { error: refusal.message },
        { status: refusal.status }
      );
    }

    // Create new user
    const createResult = await createUser({ email });

    if (!createResult.success || !createResult.data) {
      return NextResponse.json(
        { error: createResult.error?.message || "Failed to create user" },
        { status: 500 }
      );
    }

    user = createResult.data;
    isNewUser = true;
  } else if (findResult.error) {
    return NextResponse.json(
      { error: findResult.error.message, code: findResult.error.code },
      { status: 503 }
    );
  }

  // Create API token
  const tokenResult = await createUserToken(user!.id);

  if (!tokenResult.success || !tokenResult.data) {
    return NextResponse.json(
      { error: tokenResult.error?.message || "Failed to create session" },
      { status: 500 }
    );
  }

  const apiToken = tokenResult.data.token;

  // Set cookies
  const cookieStore = await cookies();
  cookieStore.set(getAuthCookieName(), apiToken, {
    httpOnly: true,
    secure: isSecureRequest(),
    sameSite: "lax",
    maxAge: 60 * 60 * 24 * 30, // 30 days
    path: "/",
  });
  // Set the user-info cookie (display details only; identity comes from the token)
  // (mirrors what the verify endpoint and SSO flow set)
  cookieStore.set(getUserInfoCookieName(), JSON.stringify({ email: user!.email, name: user!.name }), {
    httpOnly: true,
    secure: isSecureRequest(),
    sameSite: "lax",
    maxAge: 60 * 60 * 24 * 30,
    path: "/",
  });

  // Return direct login response
  return NextResponse.json({
    success: true,
    mode: "direct",
    isNewUser,
    user: {
      id: user!.id,
      email: user!.email,
      name: user!.name,
      max_concurrent_bots: user!.max_concurrent_bots,
      created_at: user!.created_at,
    },
    token: apiToken,
  });
}

/**
 * Send magic link endpoint - sends an email with verification link
 * OR directly authenticates if SMTP is not configured
 */
export async function POST(request: NextRequest) {
  const refused = refuseOtherOrigin(request.headers);
  if (refused) return refused;

  // Check Admin API configuration first
  const adminApiKey = process.env.VEXA_ADMIN_API_KEY;

  if (!adminApiKey || adminApiKey === "your_admin_api_key_here") {
    return NextResponse.json(
      { error: "Authentication service not configured. Please set VEXA_ADMIN_API_KEY.", code: "ADMIN_API_NOT_CONFIGURED" },
      { status: 503 }
    );
  }

  try {
    const { email } = await request.json();

    if (!email || typeof email !== "string") {
      return NextResponse.json(
        { error: "Email is required" },
        { status: 400 }
      );
    }

    // Validate email format
    if (!isValidEmailFormat(email)) {
      return NextResponse.json(
        { error: "Invalid email format" },
        { status: 400 }
      );
    }

    // Check if SMTP is configured
    const smtp = smtpSettings();
    const smtpEnabled = smtp.state === "on";
    if (smtp.state === "faulty") console.error("Sign-in mail is misconfigured:", smtp.reason);

    if (!smtpEnabled && isDirectLoginAllowed(request)) {
      console.log("Direct login enabled for local/dev dashboard:", email);
      return handleDirectLogin(email);
    }

    if (!smtpEnabled) {
      return NextResponse.json(
        {
          error: "Email authentication is not configured. Direct login is disabled for this deployment.",
          code: "AUTH_PROVIDER_NOT_CONFIGURED",
        },
        { status: 503 }
      );
    }

    // Magic Link mode. Every address gets the same answer, whether it may sign in or not.
    const address = email.toLowerCase();
    const browser = browserValue(request.cookies.get(BROWSER_COOKIE)?.value);
    const token = mintForBrowser(address, browser);
    if (!token) {
      return NextResponse.json(JWT_SECRET_NOT_CONFIGURED, { status: 503 });
    }

    const known = knowsBrowser(address, request.cookies.get(KNOWN_COOKIE)?.value);
    const verdict = await takeLinkRequest(clientAddressOf(request.headers), address, known);
    if (verdict === "client-limited") {
      return NextResponse.json(
        { error: "Too many sign-in requests. Try again in a few minutes.", code: "RATE_LIMITED" },
        { status: 429, headers: { "Retry-After": "60" } }
      );
    }
    if (verdict === "email-limited") {
      console.warn("Sign-in link not sent: too many were asked for this address in 15 minutes.");
    } else {
      startDelivery(address, `${smtp.address}/auth/verify?token=${encodeURIComponent(token)}`);
    }

    const answer = NextResponse.json({
      success: true,
      mode: "magic-link",
      message: "If this address may sign in, a sign-in link is on its way to it.",
    });
    answer.cookies.set(BROWSER_COOKIE, browser, browserCookieOptions(isSecureRequest()));
    return answer;
  } catch (error) {
    console.error("Send magic link error:", error);
    return NextResponse.json(
      { error: "An unexpected error occurred. Please try again.", details: (error as Error).message },
      { status: 500 }
    );
  }
}
