/**
 * The command `make login` runs: an operator signs a bot account in and the session is uploaded.
 *
 * Opens the platform's sign-in page, waits for the person, confirms the sign-in, then uploads the
 * session profile to the deployment's store. Bots of a deployment set to join signed-in restore it.
 *
 * Environment:
 *   AUTH_PLATFORM          google | zoom | teams (default google)
 *   BOT_USERDATA_S3_PATH   the session's prefix in the store
 *   BOT_S3_ENDPOINT        the store's endpoint
 *   BOT_S3_BUCKET          the store's bucket
 *   LOGIN_S3_ACCESS_KEY / LOGIN_S3_SECRET_KEY
 *                          a key pair that can write the prefix; the bots' own pair is read-only
 *   LOGIN_PROFILE_DIR      where the live profile is written (default BROWSER_DATA_DIR)
 *   LOGIN_TIMEOUT_MS       how long to wait for the person (default 10 min)
 *
 * Exit code 0: signed in and, when a store is configured, uploaded. Exit code 1: the sign-in was
 * not confirmed (the store is untouched), or the upload sent nothing.
 */
import { provisionLogin } from './login';
import { BROWSER_DATA_DIR } from './session/profile-dir';
import { syncBrowserDataToS3, type S3Config } from './session/s3-store';
import type { AuthPlatform } from './types';

const PLATFORMS: AuthPlatform[] = ["google", "zoom", "teams"];

/** Read the environment, run the sign-in, upload the session; returns the exit code. */
async function main(): Promise<number> {
  const raw = (process.env.AUTH_PLATFORM || process.argv[2] || 'google').toLowerCase();
  if (!PLATFORMS.includes(raw as AuthPlatform)) {
    console.error(`[provision-login] unknown platform '${raw}' — expected one of: ${PLATFORMS.join(', ')}`);
    return 1;
  }
  const platform = raw as AuthPlatform;
  const profileDir = process.env.LOGIN_PROFILE_DIR || BROWSER_DATA_DIR;
  const timeoutMs = Number(process.env.LOGIN_TIMEOUT_MS) > 0 ? Number(process.env.LOGIN_TIMEOUT_MS) : 600_000;

  const s3: S3Config = {
    userdataS3Path: process.env.BOT_USERDATA_S3_PATH || undefined,
    s3Endpoint: process.env.BOT_S3_ENDPOINT || undefined,
    s3Bucket: process.env.BOT_S3_BUCKET || undefined,
    s3AccessKey: process.env.LOGIN_S3_ACCESS_KEY || undefined,
    s3SecretKey: process.env.LOGIN_S3_SECRET_KEY || undefined,
  };
  const s3Configured = !!(s3.userdataS3Path && s3.s3Endpoint && s3.s3Bucket);
  // Refuse before anyone signs in: the bots' BOT_S3_* pair is read-only by design, so an upload
  // needs its own writer pair, and finding that out after the human sign-in wastes the sign-in.
  if (s3Configured && !(s3.s3AccessKey && s3.s3SecretKey)) {
    console.error('[provision-login] FAILED — set LOGIN_S3_ACCESS_KEY + LOGIN_S3_SECRET_KEY to a key pair ' +
      'that can write the userdata prefix (on Compose: the storage\'s MINIO_ACCESS_KEY / MINIO_SECRET_KEY). ' +
      'The bots\' BOT_S3_* pair is read-only and cannot upload a session.');
    return 1;
  }

  console.log(`[provision-login] platform=${platform} profileDir=${profileDir} ` +
    (s3Configured ? `upload → s3://${s3.s3Bucket}/${s3.userdataS3Path}` : 'no S3 config — profile dir only'));

  // The login gate: only a validateLoggedIn-confirmed session proceeds. An aborted /
  // timed-out sign-in exits non-zero with the login verdict and touches NOTHING durable.
  const status = await provisionLogin({ platform, profileDir, timeoutMs, keepOpenMs: 2000 });
  if (!status.loggedIn) {
    console.error(`[provision-login] FAILED — login not confirmed: ${status.detail}`);
    return 1;
  }

  if (!s3Configured) {
    console.log(`[provision-login] signed in; session lives in ${profileDir} (set BOT_USERDATA_S3_PATH ` +
      `+ BOT_S3_ENDPOINT + BOT_S3_BUCKET to persist it to the deployment's userdata storage).`);
    return 0;
  }

  const uploaded = syncBrowserDataToS3(s3, profileDir);
  if (uploaded === 0) {
    console.error('[provision-login] FAILED — signed in, but zero session profile files reached ' +
      `s3://${s3.s3Bucket}/${s3.userdataS3Path} (see warnings above; check credentials/endpoint/aws CLI).`);
    return 1;
  }
  console.log(`[provision-login] SUCCESS — ${uploaded} session profile file(s) at ` +
    `s3://${s3.s3Bucket}/${s3.userdataS3Path}/browser-data; authenticated bots will restore this session.`);
  return 0;
}

main().then((code) => process.exit(code)).catch((e) => {
  console.error(`[provision-login] FAILED — ${String(e)}`);
  process.exit(1);
});
