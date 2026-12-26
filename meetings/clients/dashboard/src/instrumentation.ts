/** Next.js calls this once, before the server takes its first request, and not while the image is made. */
export async function register() {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    const { refuseBadSettings } = await import("@/lib/settings-check");
    refuseBadSettings();
    const { stampRequests } = await import("@/lib/sign-in-link/client-address");
    stampRequests();
  }
}
