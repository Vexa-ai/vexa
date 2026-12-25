/**
 * Vexa Admin API client with robust error handling
 */

const DEFAULT_TIMEOUT = 15000; // 15 seconds

export interface ApiError {
  code: string;
  message: string;
  details?: string;
  status: number;
}

export interface ApiResult<T> {
  success: boolean;
  data?: T;
  error?: ApiError;
}

/**
 * Parse error response from Vexa API
 */
async function parseErrorResponse(response: Response): Promise<ApiError> {
  const status = response.status;
  let details = "";

  try {
    const text = await response.text();
    try {
      const json = JSON.parse(text);
      const found = json.detail || json.message || json.error || text;
      // FastAPI answers a validation error with a list of objects; the caller shows details as text.
      details = typeof found === "string" ? found : JSON.stringify(found);
    } catch {
      details = text;
    }
  } catch {
    details = "Could not read error response";
  }

  // Map status codes to user-friendly messages
  switch (status) {
    case 401:
      return {
        code: "UNAUTHORIZED",
        message: "Invalid API credentials. Check your Admin API key.",
        details,
        status,
      };
    case 403:
      return {
        code: "FORBIDDEN",
        message: "Access denied. Your API key may not have sufficient permissions.",
        details,
        status,
      };
    case 404:
      return {
        code: "NOT_FOUND",
        message: "Resource not found",
        details,
        status,
      };
    case 409:
      return {
        code: "CONFLICT",
        message: "Resource already exists",
        details,
        status,
      };
    case 422:
      return {
        code: "VALIDATION_ERROR",
        message: "Invalid data provided",
        details,
        status,
      };
    case 429:
      return {
        code: "RATE_LIMITED",
        message: "Too many requests. Please try again later.",
        details,
        status,
      };
    case 500:
      return {
        code: "SERVER_ERROR",
        message: "Vexa API server error. Please try again later.",
        details,
        status,
      };
    case 502:
    case 503:
    case 504:
      return {
        code: "SERVICE_UNAVAILABLE",
        message: "Vexa API is temporarily unavailable. Please try again later.",
        details,
        status,
      };
    default:
      return {
        code: "UNKNOWN_ERROR",
        message: `API request failed with status ${status}`,
        details,
        status,
      };
  }
}

/**
 * Make a request to Vexa Admin API with proper error handling
 */
async function adminRequest<T>(
  path: string,
  options: RequestInit = {},
  timeout = DEFAULT_TIMEOUT
): Promise<ApiResult<T>> {
  const VEXA_ADMIN_API_URL = process.env.VEXA_ADMIN_API_URL || "";
  const VEXA_ADMIN_API_KEY = process.env.VEXA_ADMIN_API_KEY || "";

  if (!VEXA_ADMIN_API_URL || !VEXA_ADMIN_API_KEY || VEXA_ADMIN_API_KEY === "your_admin_api_key_here") {
    return {
      success: false,
      error: {
        code: "NOT_CONFIGURED",
        message: "Admin API key is not configured",
        status: 500,
      },
    };
  }

  const url = `${VEXA_ADMIN_API_URL}${path}`;
  // The limit holds until the body is read, not only until the headers come.
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeout);

  try {
    const response = await fetch(url, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        "X-Admin-API-Key": VEXA_ADMIN_API_KEY,
        ...options.headers,
      },
      signal: controller.signal,
    });

    if (!response.ok) {
      const error = await parseErrorResponse(response);
      return { success: false, error };
    }

    // Handle empty responses (204 No Content)
    if (response.status === 204) {
      return { success: true };
    }

    const data = await response.json();
    return { success: true, data };
  } catch (error) {
    const err = error as Error;

    // Handle timeout/abort
    if (err.name === "AbortError") {
      return {
        success: false,
        error: {
          code: "TIMEOUT",
          message: "Request timed out. Vexa API may be slow or unreachable.",
          status: 408,
        },
      };
    }

    // Node's fetch rejects with "fetch failed" and keeps why in err.cause. The operator's log
    // names the reason and the setting; the person is told only that the service is not there.
    const cause = (err as Error & { cause?: { code?: unknown } }).cause;
    const why = typeof cause?.code === "string" ? cause.code : err.message;
    const unreachable = "The account service cannot be reached right now. Please try again later.";
    if (/fetch|network|ENOTFOUND|getaddrinfo|ECONNREFUSED/.test(err.message)) {
      console.error(`[admin-api] cannot reach admin-api (${why}); check VEXA_ADMIN_API_URL`);
    }

    // Handle network errors
    if (err.message.includes("fetch") || err.message.includes("network") || err.message.includes("ENOTFOUND")) {
      return {
        success: false,
        error: {
          code: "NETWORK_ERROR",
          message: unreachable,
          details: err.message,
          status: 0,
        },
      };
    }

    // Handle DNS errors
    if (err.message.includes("getaddrinfo")) {
      return {
        success: false,
        error: {
          code: "DNS_ERROR",
          message: unreachable,
          details: err.message,
          status: 0,
        },
      };
    }

    // Handle connection refused
    if (err.message.includes("ECONNREFUSED")) {
      return {
        success: false,
        error: {
          code: "CONNECTION_REFUSED",
          message: "Connection refused. Vexa API may not be running.",
          details: err.message,
          status: 0,
        },
      };
    }

    return {
      success: false,
      error: {
        code: "UNKNOWN_ERROR",
        message: "An unexpected error occurred",
        details: err.message,
        status: 0,
      },
    };
  } finally {
    clearTimeout(timeoutId);
  }
}

// ============================================================================
// User API
// ============================================================================

export interface VexaUserData {
  id: string;
  email: string;
  name: string;
  max_concurrent_bots: number;
  created_at: string;
  data?: Record<string, unknown>;
}

/**
 * Find user by email
 */
export async function findUserByEmail(email: string): Promise<ApiResult<VexaUserData>> {
  return adminRequest<VexaUserData>(`/admin/users/email/${encodeURIComponent(email)}`);
}

/**
 * Create a new user
 */
export async function createUser(data: {
  email: string;
  name?: string;
  max_concurrent_bots?: number;
}): Promise<ApiResult<VexaUserData>> {
  return adminRequest<VexaUserData>("/admin/users", {
    method: "POST",
    body: JSON.stringify({
      email: data.email,
      name: data.name || data.email.split("@")[0],
      max_concurrent_bots: data.max_concurrent_bots ?? 3,
    }),
  });
}

/**
 * May this address get an account by signing in? admin-api decides by its sign-in list; `list_set` says whether one is set.
 */
export async function askSigninAdmission(
  email: string
): Promise<ApiResult<{ admitted: boolean; list_set: boolean }>> {
  return adminRequest("/admin/signin-admission", { method: "POST", body: JSON.stringify({ email }) });
}

/** Record that a sign-in link is used. `first` the first time; every later time the error is CONFLICT. */
export async function redeemSigninLink(id: string, expiresAt: number): Promise<ApiResult<{ first: boolean }>> {
  return adminRequest("/admin/signin-links/redeem", {
    method: "POST",
    body: JSON.stringify({ jti: id, expires_at: expiresAt }),
  });
}

/** Count one request for `key` and say whether it is within `limit` for this window. */
export async function takeRate(
  key: string,
  limit: number,
  windowSeconds: number
): Promise<ApiResult<{ allowed: boolean; count: number }>> {
  return adminRequest("/admin/rate/take", {
    method: "POST",
    body: JSON.stringify({ key, limit, window_sec: windowSeconds }),
  });
}

/** Tie an account to a provider's id of the person: `first` or `same`. CONFLICT when it is tied to another. */
export async function bindProviderSubject(userId: string, subject: string): Promise<ApiResult<{ bound: string }>> {
  return adminRequest(`/admin/users/${encodeURIComponent(userId)}/provider-subject`, {
    method: "PUT",
    body: JSON.stringify({ subject }),
  });
}

/** The name of the key a sign-in puts in the browser's cookie. */
export const LOGIN_KEY_NAME = "dashboard-login";

/** True for the names clients give a sign-in's credential. The key list leaves those out, and nobody
 *  may give one to a key of their own. admin-api marks the same names (`sessions.is_sign_in`). */
export function isSignInName(name: string | null | undefined): boolean {
  const n = (name ?? "").trim().toLowerCase();
  return ["terminal-login", "webapp-login", LOGIN_KEY_NAME].includes(n) || n.startsWith("company:");
}

/** How long that key lives: the 30 days of the cookie that carries it. */
const LOGIN_KEY_SECONDS = 60 * 60 * 24 * 30;

/**
 * Mint the key a sign-in puts in the browser's cookie. It ends when the cookie does.
 */
export async function createUserToken(userId: string): Promise<ApiResult<{ token: string }>> {
  const q = new URLSearchParams({
    scopes: "bot,tx,browser",
    name: LOGIN_KEY_NAME,
    expires_in: String(LOGIN_KEY_SECONDS),
  });
  return adminRequest<{ token: string }>(`/admin/users/${encodeURIComponent(userId)}/tokens?${q}`, {
    method: "POST",
  });
}

// ============================================================================
// Health Check
// ============================================================================

/**
 * Check if Admin API is reachable and properly configured
 */
export async function checkAdminApiHealth(): Promise<ApiResult<{ reachable: boolean }>> {
  const result = await adminRequest<VexaUserData[]>("/admin/users?limit=1");

  if (result.success) {
    return { success: true, data: { reachable: true } };
  }

  // 401/403 means API is reachable but credentials are wrong
  if (result.error?.status === 401 || result.error?.status === 403) {
    return {
      success: false,
      error: {
        ...result.error,
        message: "Vexa API is reachable but Admin API key is invalid",
      },
    };
  }

  return {
    success: false,
    error: result.error,
  };
}
