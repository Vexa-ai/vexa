/** Preferences are made safe: no old tabs reopened, no password manager, every other key kept. */
import { readFileSync, writeFileSync } from 'fs';
import { join } from 'path';
import { normalizePreferences, prepareSignInProfile } from '../preferences';
import { check, isClean, oldPrefs, tempDir, finish } from './support';

const cleanPrefs = normalizePreferences(Buffer.from(JSON.stringify(oldPrefs)));
isClean(cleanPrefs, 'normalizePreferences');
// An account saved under the New-Tab rule (restore_on_startup 5) is set back to continue: with 5,
// Chromium deletes session-only cookies (Zoom's sign-in cookies) at start.
isClean(normalizePreferences(Buffer.from(JSON.stringify({ ...oldPrefs, profile: { ...oldPrefs.profile, exit_type: 'Normal', exited_cleanly: true },
  session: { restore_on_startup: 5, other: 'kept' } }))), 'a New-Tab profile');
check(normalizePreferences(cleanPrefs) === cleanPrefs, 'clean Preferences come back unchanged (same bytes)');
const notJson = Buffer.from('not json');
check(normalizePreferences(notJson) === notJson, 'Preferences that are not JSON are left as they are');

// a fresh sign-in profile (the person types the password there): no password manager, no autofill
const signinDir = tempDir();
prepareSignInProfile(signinDir);
{ const f = JSON.parse(readFileSync(join(signinDir, 'Default', 'Preferences'), 'utf8'));
  check(f.credentials_enable_service === false && f.credentials_enable_autosignin === false && f.profile?.password_manager_leak_detection === false
    && f.autofill?.profile_enabled === false && f.autofill?.credit_card_enabled === false, 'a fresh sign-in profile: no password manager, no autofill'); }
writeFileSync(join(signinDir, 'Default', 'Preferences'), JSON.stringify({ ...oldPrefs, credentials_enable_service: true }));
prepareSignInProfile(signinDir);
isClean(readFileSync(join(signinDir, 'Default', 'Preferences')), 'an existing sign-in profile');

finish('session preferences');
