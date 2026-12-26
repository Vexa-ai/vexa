/**
 * What a stored browser session is: the files of a Chromium profile named by the
 * session-profile.v1 contract, and of those, the ones a session actually carries.
 *
 * The definition is read from this package's copy of the contract's schema. meeting-api reads the
 * same schema for its write-back route, so both sides accept exactly the same paths.
 */
import SESSION_PROFILE_CONTRACT from '../session-profile.v1.schema.json';

// ── The session profile ───────────────────────────────────────────────────

/** The shape of the contract's profile (`#/$defs/Profile`). */
export interface SessionProfileSpec {
  /** Exact profile-relative paths (cookies, login data, preferences, web data). */
  readonly files: readonly string[];
  /** LevelDB folders (Local Storage, Session Storage). Only their files matching `leveldbFile` belong. */
  readonly leveldbDirs: readonly string[];
  /** Regex source for a LevelDB file name; meeting-api compiles the same string. */
  readonly leveldbFile: string;
  readonly maxFileBytes: number;
  readonly maxTotalBytes: number;
  readonly maxFiles: number;
}

const SPEC: SessionProfileSpec = SESSION_PROFILE_CONTRACT.$defs.SessionProfile.const;

/** The one definition of what a stored session may contain (frozen). */
export const SESSION_PROFILE: SessionProfileSpec = Object.freeze({
  files: Object.freeze([...SPEC.files]),
  leveldbDirs: Object.freeze([...SPEC.leveldbDirs]),
  leveldbFile: SPEC.leveldbFile,
  maxFileBytes: SPEC.maxFileBytes,
  maxTotalBytes: SPEC.maxTotalBytes,
  maxFiles: SPEC.maxFiles,
});

const LEVELDB_FILE = new RegExp(SESSION_PROFILE.leveldbFile);

const CONTROL_CHAR = /[\u0000-\u001f\u007f]/;

/**
 * True when `rel` (profile-relative, "/"-separated) names a path of the profile. Never true for a
 * path with an empty, "." or ".." segment, a backslash, a control character, a leading "/", or
 * over 512 characters. The contract's path vectors hold this to meeting-api's matcher.
 */
export function isSessionProfilePath(rel: string): boolean {
  if (typeof rel !== 'string' || !rel || rel.length > 512) return false;
  if (CONTROL_CHAR.test(rel) || rel.includes('\\') || rel.startsWith('/')) return false;
  const parts = rel.split('/');
  if (parts.some((p) => p === '' || p === '.' || p === '..')) return false;
  if (SESSION_PROFILE.files.includes(rel)) return true;
  const dir = parts.slice(0, -1).join('/');
  return SESSION_PROFILE.leveldbDirs.includes(dir) && LEVELDB_FILE.test(parts[parts.length - 1]);
}

// ── What a stored session carries ─────────────────────────────────────────

/** Tab state of the browser that wrote it. A sign-in does not need it. */
export const SESSION_STATE_DIRS: readonly string[] = Object.freeze(["Default/Session Storage"]);

/** Saved passwords, autofill and payment data. A bot account carries a session, never a credential. */
export const CREDENTIAL_FILES: readonly string[] = Object.freeze([
  "Default/Login Data", "Default/Login Data-journal",
  "Default/Login Data For Account", "Default/Login Data For Account-journal",
  "Default/Web Data", "Default/Web Data-journal",
]);

/** True when `rel` is a profile path that is neither tab state nor a credential file. */
export function isCarriedProfilePath(rel: string): boolean {
  return isSessionProfilePath(rel) && !CREDENTIAL_FILES.includes(rel)
    && !SESSION_STATE_DIRS.includes(rel.split('/').slice(0, -1).join('/'));
}
