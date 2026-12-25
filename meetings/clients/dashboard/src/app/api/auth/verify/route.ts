// Turns a mailed sign-in link into a session.
import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";
import { registrationRefusal } from "@/lib/registration";
import { findUserByEmail, createUser, createUserToken, type ApiError } from "@/lib/vexa-admin-api";
import { getAuthCookieName, getUserInfoCookieName } from "@/lib/auth-cookies";
import { JWT_SECRET_NOT_CONFIGURED } from "@/lib/jwt-secret";
import { refuseOtherOrigin } from "@/lib/same-origin";
import {
  BROWSER_COOKIE, KNOWN_COOKIE, browserCookieOptions, knownCookieOptions, knownValue, spendLink, type LinkRefusal,
} from "@/lib/sign-in-link/token";

function isSecureRequest(): boolean {
  return process.env.NEXTAUTH_URL?.startsWith("https://") ||
         process.env.DASHBOARD_URL?.startsWith("https://") ||
         false;
}

interface VerifyErrorResponse {
  error: string;
  code?: string;
  details?: string;
  canRetry?: boolean;
}

/**
 * Create a standardized error response
 */
function errorResponse(
  message: string,
  status: number,
  code?: string,
  details?: string,
  canRetry = false
): NextResponse<VerifyErrorResponse> {
  return NextResponse.json(
    { error: message, code, details, canRetry },
    { status }
  );
}

/** The answer to a link that signs nobody in. */
function linkRefused(reason: LinkRefusal): NextResponse {
  switch (reason) {
    case "not-configured":
      return NextResponse.json(JWT_SECRET_NOT_CONFIGURED, { status: 503 });
    case "expired":
      return errorResponse("This link has expired. Please request a new one.", 401, "TOKEN_EXPIRED");
    case "used":
      return errorResponse("This link was already used. A link works once. Please request a new one.", 401, "LINK_USED");
    case "other-browser":
      return errorResponse(
        "This link works only in the browser you asked for it from, and only until you sign in there. Please request a new one in this browser.",
        403,
        "OTHER_BROWSER"
      );
    case "unavailable":
      return errorResponse(
        "The link could not be checked right now. It has not been used: try again in a minute.",
        503,
        "SERVICE_UNAVAILABLE",
        undefined,
        true
      );
    default:
      return errorResponse("Invalid verification link. Please request a new one.", 401, "INVALID_TOKEN");
  }
}

/** What a person is told once the link is used up: it works once, so trying it again cannot help. */
const LINK_SPENT = "This link has been used and cannot be tried again. Please request a new one.";

/**
 * A sign-in that failed after its link was used up. The browser asked to be this link's person, so
 * a session it still holds from an earlier sign-in is ended: it must not go on as someone else.
 * The answer offers no retry and, unless the address itself was refused, asks for a new link, since
 * the same link is refused from now on.
 */
async function failedAfterSpend(answer: NextResponse<VerifyErrorResponse>): Promise<NextResponse> {
  const cookieStore = await cookies();
  cookieStore.delete(getAuthCookieName());
  cookieStore.delete(getUserInfoCookieName());
  const said = await answer.json();
  // A refused address gets no new link either, so it is told only why it was refused.
  if (answer.status === 403) return NextResponse.json({ ...said, canRetry: false }, { status: answer.status });
  const reason = said.error.replace(/\s*(Please )?try again[^.]*\.$/i, "").replace(/([^.!?])$/, "$1.");
  return NextResponse.json(
    { ...said, error: `${reason} ${LINK_SPENT}`, canRetry: false },
    { status: answer.status }
  );
}

/**
 * Convert API error to HTTP response
 */
function apiErrorToResponse(apiError: ApiError, context: string): NextResponse<VerifyErrorResponse> {
  const canRetry = ["TIMEOUT", "NETWORK_ERROR", "SERVICE_UNAVAILABLE", "SERVER_ERROR"].includes(apiError.code);

  // Add context to the message
  const message = `${context}: ${apiError.message}`;

  // Map API error codes to appropriate HTTP status
  const statusMap: Record<string, number> = {
    NOT_CONFIGURED: 503,
    UNAUTHORIZED: 401,
    FORBIDDEN: 403,
    NOT_FOUND: 404,
    CONFLICT: 409,
    VALIDATION_ERROR: 400,
    RATE_LIMITED: 429,
    SERVER_ERROR: 502,
    SERVICE_UNAVAILABLE: 503,
    TIMEOUT: 504,
    NETWORK_ERROR: 503,
    DNS_ERROR: 503,
    CONNECTION_REFUSED: 503,
  };

  const status = statusMap[apiError.code] || 500;

  return errorResponse(message, status, apiError.code, apiError.details, canRetry);
}

/**
 * Verify magic link token and complete login
 */
export async function POST(request: NextRequest) {
  const VEXA_ADMIN_API_KEY = process.env.VEXA_ADMIN_API_KEY || "";

  // Check configuration first
  if (!VEXA_ADMIN_API_KEY || VEXA_ADMIN_API_KEY === "your_admin_api_key_here") {
    return errorResponse(
      "Authentication service not configured. Please contact the administrator.",
      503,
      "NOT_CONFIGURED"
    );
  }

  const refused = refuseOtherOrigin(request.headers);
  if (refused) return refused;

  let spent = false;
  try {
    const body = await request.json();
    const { token } = body;

    if (!token || typeof token !== "string") {
      return errorResponse("Verification token is required", 400, "MISSING_TOKEN");
    }

    // Step 1: Check the link and use it up. This comes before the account and its key are made, so a
    // failure after it costs the person a new link and never lets one link sign in twice.
    const link = await spendLink(token, request.cookies.get(BROWSER_COOKIE)?.value);
    if (!link.ok) return linkRefused(link.reason);
    spent = true;
    const email = link.email;

    // Step 2: Try to find existing user
    const findResult = await findUserByEmail(email);

    let user;
    let isNewUser = false;

    if (findResult.success && findResult.data) {
      // User exists
      user = findResult.data;
    } else if (findResult.error?.code === "NOT_FOUND") {
      // User doesn't exist - check if registration is allowed
      isNewUser = true;
    } else if (findResult.error) {
      // API error occurred
      return failedAfterSpend(apiErrorToResponse(findResult.error, "Failed to verify account"));
    }

    // Step 3: Create new user if needed
    if (isNewUser) {
      // Check registration restrictions
      const refusal = await registrationRefusal(email);

      if (refusal) {
        return failedAfterSpend(refusal.status === 403
          ? errorResponse(refusal.message, 403, "REGISTRATION_BLOCKED")
          : errorResponse(refusal.message, 503, "SERVICE_UNAVAILABLE", undefined, true));
      }

      // Create the user
      const createResult = await createUser({ email });

      if (!createResult.success || !createResult.data) {
        if (createResult.error) {
          // Check if user was created in a race condition
          if (createResult.error.code === "CONFLICT") {
            // User was created between our check and create, try to find again
            const retryFind = await findUserByEmail(email);
            if (retryFind.success && retryFind.data) {
              user = retryFind.data;
            } else {
              return failedAfterSpend(apiErrorToResponse(createResult.error, "Failed to create account"));
            }
          } else {
            return failedAfterSpend(apiErrorToResponse(createResult.error, "Failed to create account"));
          }
        } else {
          return failedAfterSpend(errorResponse("Failed to create account", 500, "CREATE_FAILED"));
        }
      } else {
        user = createResult.data;
      }
    }

    // Step 4: Create API token for the user
    const tokenResult = await createUserToken(user!.id);

    if (!tokenResult.success || !tokenResult.data) {
      if (tokenResult.error) {
        return failedAfterSpend(apiErrorToResponse(tokenResult.error, "Failed to create session"));
      }
      return failedAfterSpend(errorResponse("Failed to create session", 500, "TOKEN_CREATE_FAILED"));
    }

    const apiToken = tokenResult.data.token;

    // Step 5: Set token in HTTP-only cookie
    const cookieStore = await cookies();
    cookieStore.set(getAuthCookieName(), apiToken, {
      httpOnly: true,
      secure: isSecureRequest(),
      sameSite: "lax",
      maxAge: 60 * 60 * 24 * 30, // 30 days
      path: "/",
    });
    // Set the user-info cookie (display details only; identity comes from the token)
    cookieStore.set(getUserInfoCookieName(), JSON.stringify({ email: user!.email, name: user!.name }), {
      httpOnly: true,
      secure: isSecureRequest(),
      sameSite: "lax",
      maxAge: 60 * 60 * 24 * 30,
      path: "/",
    });
    // Drop the browser's mark, in the same store: when a route uses both `cookies()` and the answer's own
    // cookies, Next writes the answer's lines anew and leaves out a Max-Age of 0.
    cookieStore.set(BROWSER_COOKIE, "", { ...browserCookieOptions(isSecureRequest()), maxAge: 0 });

    const known = knownValue(email);
    if (known) cookieStore.set(KNOWN_COOKIE, known, knownCookieOptions(isSecureRequest()));

    // Step 6: Return success with user info
    return NextResponse.json({
      success: true,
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
  } catch (error) {
    console.error("Verify error:", error);
    const err = error as Error;

    // Check for JSON parse errors
    if (err.message.includes("JSON")) {
      return errorResponse("Invalid request format", 400, "INVALID_REQUEST");
    }

    const unexpected = errorResponse(
      "An unexpected error occurred. Please try again.",
      500,
      "INTERNAL_ERROR",
      err.message,
      true
    );
    return spent ? failedAfterSpend(unexpected) : unexpected;
  }
}
