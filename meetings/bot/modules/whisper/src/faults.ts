/**
 * The failure vocabulary: every HTTP status and network error becomes one typed error, so a caller can say why
 * there is no transcript instead of showing nothing.
 */

import { bodySaysOverloaded } from './stt-gate.js';

export type TranscriptionFaultKind =
  | 'payment_required'   // 402: out of balance
  | 'unauthorized'       // 401, 403: bad or expired token
  | 'rate_limited'       // 429
  | 'unavailable'        // 5xx or a network error
  | 'timeout'            // no answer in time, or 408 from the service
  | 'bad_request'        // any other 4xx, or an endpoint the URL guard refused
  | 'unknown';

export class TranscriptionError extends Error {
  readonly source = 'stt' as const;
  constructor(
    readonly kind: TranscriptionFaultKind,
    readonly status: number | undefined,
    readonly detail: string | undefined,
    readonly retryable: boolean,
    /** The service said it is overloaded: the gate pauses every request, not only this one. */
    readonly overloaded: boolean = false,
    /** The service's Retry-After in ms, when it gave one. */
    readonly retryAfterMs?: number,
  ) {
    super(`stt ${kind}${status ? ` (HTTP ${status})` : ''}${detail ? `: ${detail}` : ''}`);
    this.name = 'TranscriptionError';
  }
}

export function classifyHttp(status: number, detail?: string, retryAfterMs?: number): TranscriptionError {
  if (status === 402) return new TranscriptionError('payment_required', status, detail, false);
  if (status === 401 || status === 403) return new TranscriptionError('unauthorized', status, detail, false);
  if (status === 408) return new TranscriptionError('timeout', status, detail, true);
  if (status === 429) return new TranscriptionError('rate_limited', status, detail, true, true, retryAfterMs);
  if (status === 503 || (status >= 500 && bodySaysOverloaded(detail))) {
    return new TranscriptionError('unavailable', status, detail, true, true, retryAfterMs);
  }
  if (status >= 500) return new TranscriptionError('unavailable', status, detail, true);
  if (status >= 400) return new TranscriptionError('bad_request', status, detail, false);
  return new TranscriptionError('unknown', status, detail, false);
}

/** Anything thrown, as a fault: an abort is a timeout, the rest a service that cannot be reached. */
export function toFault(err: any): TranscriptionError {
  if (err instanceof TranscriptionError) return err;
  return new TranscriptionError(err?.name === 'AbortError' ? 'timeout' : 'unavailable', undefined, err?.message, true);
}
