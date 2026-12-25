// What the log may say of a failed answer by the AI provider.

interface Fault {
  name?: string;
  message?: string;
  statusCode?: number;
  lastError?: unknown;
}

/**
 * One line for the log. The AI library's errors carry the request, and that holds the transcript, so an
 * error is never logged whole. The provider's own words are kept only for a call it refused; any other
 * error of the library can quote the prompt or the answer in its message.
 */
export function aiFaultLine(error: unknown): string {
  const fault = (error ?? {}) as Fault;
  if (fault.name === "AI_RetryError" && fault.lastError) return aiFaultLine(fault.lastError);
  const name = fault.name ?? "Error";
  const status = fault.statusCode ? ` HTTP ${fault.statusCode}` : "";
  const speaks = !name.startsWith("AI_") || name === "AI_APICallError";
  return `${name}${status}${speaks && fault.message ? `: ${fault.message.slice(0, 300)}` : ""}`;
}
