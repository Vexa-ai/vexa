/**
 * The first line of the tape and of each sidecar: what the file is, and which build wrote it.
 *
 * A stored session outlives the deployment that made it, so each file names its build; a sidecar
 * names its session too, because it is often handed around without its tape.
 */
import { isMixedLanePlatform, type Invocation } from '../config/config.js';
import { sessionName, type SidecarPart } from './parts.js';

/** The captured-signal.v1 SessionHeader for this invocation. */
export function sessionHeader(inv: Invocation, startedAt: number): Record<string, unknown> {
  return {
    type: 'captured_signal_header',
    v: 1,
    platform: inv.platform,
    native_meeting_id: inv.nativeMeetingId ?? inv.connectionId ?? 'session',
    language: inv.language ?? null,
    lane: isMixedLanePlatform(inv.platform) ? 'mixed' : 'gmeet',
    sample_rate: 16000,
    started_at: new Date(startedAt).toISOString(),
    image_version: imageVersion(),
    ...(inv.connectionId ? { trace_id: inv.connectionId } : {}),
  };
}

/** The first line of a sidecar file. */
export function sidecarHeader(part: SidecarPart, inv: Invocation, startedAt: number): Record<string, unknown> {
  return {
    type: 'sidecar_header',
    v: 1,
    part,
    session_uid: sessionName(inv),
    platform: inv.platform,
    image_version: imageVersion(),
    started_at: new Date(startedAt).toISOString(),
  };
}

/** The build stamped into the image (`VEXA_IMAGE_VERSION`); `unknown` when unset or empty, never a guess. */
export function imageVersion(raw: string | undefined = process.env.VEXA_IMAGE_VERSION): string {
  const v = (raw ?? '').trim();
  return v === '' ? 'unknown' : v;
}
