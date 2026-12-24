/**
 * The profile's Preferences file made safe for a bot: it reopens no earlier pages and never saves
 * or offers a password, an address or a card. Everything else in the file is kept.
 *
 * Trap: `session.restore_on_startup` must be 1 ("continue where you left off"). With any other
 * value Chromium deletes session-only cookies at start, and some platforms' sign-in cookies are
 * session-only: the account would come back signed out. No earlier tab is reopened anyway,
 * because tab state is never carried.
 */
import { existsSync, mkdirSync, lstatSync, readFileSync, writeFileSync } from 'fs';
import { join } from 'path';
import { realDirChain } from './real-dir';

export const PREFERENCES = "Default/Preferences";

/** Chromium's `session.restore_on_startup` value for "continue where you left off". */
const RESTORE_CONTINUE = 1;

/** The Preferences bytes with SAFE_PREFERENCES applied. Bytes that are not a JSON object, or need no change, come back as the same Buffer. */
export function normalizePreferences(data: Buffer): Buffer {
  let prefs: any;
  try { prefs = JSON.parse(data.toString('utf8')); } catch { return data; }
  if (!prefs || typeof prefs !== 'object' || Array.isArray(prefs)) return data;
  const obj = (v: unknown): Record<string, unknown> => (v && typeof v === 'object' && !Array.isArray(v) ? v as Record<string, unknown> : {});
  const profile = obj(prefs.profile);
  const session = obj(prefs.session);
  const autofill = obj(prefs.autofill);
  if (profile.exit_type === 'Normal' && profile.exited_cleanly === true
    && session.restore_on_startup === RESTORE_CONTINUE && !('startup_urls' in session)
    && hasNoCredentialPrefs(prefs)) return data;
  prefs.profile = { ...profile, exit_type: 'Normal', exited_cleanly: true, password_manager_leak_detection: false };
  const { startup_urls: _dropped, ...rest } = session;
  prefs.session = { ...rest, restore_on_startup: RESTORE_CONTINUE };
  prefs.credentials_enable_service = false;
  prefs.credentials_enable_autosignin = false;
  prefs.autofill = { ...autofill, profile_enabled: false, credit_card_enabled: false };
  return Buffer.from(JSON.stringify(prefs), 'utf8');
}

/**
 * A bot browser never saves or offers a password, an address or a card: Chromium's own prefs
 * (names checked in the Chromium binary the bots run, 10 Nov): `credentials_enable_service` (offer to
 * save passwords), `credentials_enable_autosignin`, `profile.password_manager_leak_detection`,
 * `autofill.profile_enabled`, `autofill.credit_card_enabled` — all false. Prefs only: nothing about
 * how the browser presents itself to a site changes.
 */
function hasNoCredentialPrefs(prefs: any): boolean {
  return prefs.credentials_enable_service === false && prefs.credentials_enable_autosignin === false
    && prefs.profile?.password_manager_leak_detection === false
    && prefs.autofill?.profile_enabled === false && prefs.autofill?.credit_card_enabled === false;
}

/**
 * Before a person signs in on a fresh profile: give it the safe Preferences, creating the file if
 * missing. Never throws; a profile it cannot write is logged.
 */
export function prepareSignInProfile(dataDir: string): void {
  try {
    mkdirSync(join(dataDir, 'Default'), { recursive: true });
    if (!realDirChain(dataDir, 'Default')) { console.log('[session-store] sign-in profile: Default is not a real directory; prefs not set'); return; }
    const abs = join(dataDir, 'Default', 'Preferences');
    let before = Buffer.from('{}');
    if (existsSync(abs)) {
      if (!lstatSync(abs).isFile()) { console.log('[session-store] sign-in profile: Preferences is not a regular file; prefs not set'); return; }
      before = readFileSync(abs);
    }
    const after = normalizePreferences(before);
    if (after !== before || !existsSync(abs)) writeFileSync(abs, after, { mode: 0o600 });
  } catch (e: any) {
    console.log(`[session-store] sign-in profile: prefs not set (${String(e?.code || e?.name || 'error')})`);
  }
}

/** Normalise the Preferences file of a profile folder in place. Does nothing if there is none. */
export function normalizeProfileDir(dataDir: string): void {
  const abs = join(dataDir, ...PREFERENCES.split('/'));
  try {
    if (!realDirChain(dataDir, 'Default') || !lstatSync(abs).isFile()) return;
    const before = readFileSync(abs);
    const after = normalizePreferences(before);
    if (after !== before) writeFileSync(abs, after, { mode: 0o600 });
  } catch { /* no Preferences: nothing to reset */ }
}
