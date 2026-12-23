/**
 * A log line from inside the page: to `window.logBot` when the host put one there, else nowhere.
 * Never throws: a failed log line must not stop a recording.
 */
export function pageLog(msg: string): void {
  try { (window as any).logBot?.(`[record-chunker] ${msg}`); } catch { /* the page may be closing */ }
}
