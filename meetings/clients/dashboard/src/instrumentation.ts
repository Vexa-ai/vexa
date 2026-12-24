/** Next.js calls this once, before the server takes its first request. */
export async function register() {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    const { stampRequests } = await import("@/lib/sign-in-link/client-address");
    stampRequests();
  }
}
