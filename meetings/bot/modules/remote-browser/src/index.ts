/**
 * The door of @vexa/remote-browser: sign in once, save the session, start a later browser with it.
 */

// Session store (persist / retrieve)
export {
  BROWSER_DATA_DIR,
  cleanStaleLocks,
  makeEphemeralProfileDir,
  removeProfileDir,
} from './session/profile-dir';
export { syncBrowserDataFromS3 } from './session/s3-store';
export { SessionSyncError } from './session/errors';
export { SESSION_PROFILE, isSessionProfilePath, CREDENTIAL_FILES } from './session/profile';
export { readSessionProfile, writeSessionProfile } from './session/profile-files';
export type { S3Config } from './session/s3-store';
export type { SessionProfileSpec } from './session/profile';
export type { ProfileFile } from './session/profile-files';

// Launch flags (persistent-context / interactive)
export { getAuthenticatedBrowserArgs, getBrowserSessionArgs, CDP_DEBUG_ARGS } from './args';

// The one true persistent-context launch (sandboxed where it can be, with a scrubbed environment)
export { launchPersistentBrowser } from './browser';
export { browserEnv, BROWSER_ENV_KEYS } from './sandbox';
// Where an authenticated browser may navigate (the meeting's host and the platform's domains)
export {
  restrictNavigation, authenticatedNavigationDomains, AUTH_NAVIGATION_DOMAINS, hostAllowed,
  withStoredSession,
  withSiteIsolation, MeetingHostRefused,
} from './navigation';
export type { LaunchPersistentOptions } from './browser';
// Re-export the Playwright handles this brick's API traffics in, so consumers (the bot
// composition root + its adapters) type against ONE Page/BrowserContext without a direct
// playwright dependency of their own.
export type { Page, BrowserContext } from 'playwright';

// Logged-in validation + login provisioning
export { validateLoggedIn } from './validate';
export { provisionLogin } from './login';
export type { ProvisionLoginOptions } from './login';

export type { AuthPlatform, LoginStatus } from './types';
