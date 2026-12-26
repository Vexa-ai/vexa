/**
 * The browser-session workload: a person signs a bot account in, or a saved account is checked.
 *
 * When the environment carries `VEXA_BROWSER_SESSION`, the entry runs this instead of a meeting.
 *
 *   signin: the live view comes up, the browser opens at the platform's sign-in page, and on
 *           confirmed sign-in the profile's session files are PUT to `save_url`; exit 0.
 *           Not confirmed within `timeout_ms`: exit 1, nothing sent.
 *   verify: the profile is restored from `restore_url`, the browser launches on it, and
 *           `{logged_in, detail}` is POSTed to `result_url`; exit 0. A restore or a launch that fails
 *           exits 1 and posts nothing: a check that could not run is not evidence of a signed-out account.
 *
 * The live view: x11vnc serves the display on 127.0.0.1:5900 only, behind a password kept in a private
 * file; websockify on 6080 is the one listener the network reaches. The sign-in browser launches
 * without the CDP debug port.
 *
 * Limit: the profile, the token and the VNC password are never logged. Log lines start `[browser-session]`.
 */
import { spawn as nodeSpawn, type ChildProcess, type SpawnOptions } from 'node:child_process';
import { connect } from 'node:net';
import { mkdtempSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  provisionLogin as rbProvisionLogin,
  validateLoggedIn as rbValidateLoggedIn,
  launchPersistentBrowser as rbLaunchPersistentBrowser,
  readSessionProfile,
  cleanStaleLocks,
  makeEphemeralProfileDir,
  removeProfileDir,
  getAuthenticatedBrowserArgs,
  getBrowserSessionArgs,
  CDP_DEBUG_ARGS,
  type AuthPlatform,
  type LoginStatus,
  type ProvisionLoginOptions,
  type Page,
  type BrowserContext,
} from '@vexa/remote-browser';
import {
  AUTH_PLATFORM_OF, parseBrowserSession, type BrowserSessionConfig,
} from './browser-session-config.js';
import { restoreSessionFromUrl } from './restore.js';

const VNC_PORT = 5900;
const WEB_PORT = 6080;

/** What the mode touches outside itself — real by default, replaced in tests. */
export interface BrowserSessionDeps {
  spawn: (cmd: string, args: string[], opts: SpawnOptions) => ChildProcess;
  fetch: typeof fetch;
  provisionLogin: (opts: ProvisionLoginOptions) => Promise<LoginStatus>;
  launchPersistentBrowser: (opts: { dataDir: string; args: string[] }) => Promise<{ context: BrowserContext; page: Page }>;
  validateLoggedIn: (page: Page, platform: AuthPlatform) => Promise<LoginStatus>;
  /** Resolves once something listens on 127.0.0.1:port, rejects after timeoutMs. */
  waitForPort: (port: number, timeoutMs: number) => Promise<void>;
  log: (line: string) => void;
  /** A fresh, private profile dir (removed by the mode when it ends). */
  makeProfileDir: () => string;
  novncDir: string;
}

export function waitForLocalPort(port: number, timeoutMs: number): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve, reject) => {
    const attempt = (): void => {
      const sock = connect({ host: '127.0.0.1', port });
      sock.once('connect', () => { sock.destroy(); resolve(); });
      sock.once('error', () => {
        sock.destroy();
        if (Date.now() >= deadline) reject(new Error(`nothing listens on 127.0.0.1:${port} after ${timeoutMs} ms`));
        else setTimeout(attempt, 200);
      });
    };
    attempt();
  });
}

function defaultDeps(): BrowserSessionDeps {
  return {
    spawn: nodeSpawn,
    fetch: (...a) => fetch(...a),
    provisionLogin: rbProvisionLogin,
    launchPersistentBrowser: rbLaunchPersistentBrowser,
    validateLoggedIn: rbValidateLoggedIn,
    waitForPort: waitForLocalPort,
    log: (line) => console.log(line),
    makeProfileDir: makeEphemeralProfileDir,
    novncDir: process.env.VEXA_NOVNC_DIR || '/usr/share/novnc',
  };
}

/** The sign-in browser's flags: the interactive set, without the CDP debug port — websockify is the
 *  workload's only listener. */
export function signinBrowserArgs(): string[] {
  return getBrowserSessionArgs().filter((a) => !CDP_DEBUG_ARGS.includes(a));
}

/** Run a command to completion; resolves with its exit code. Its output is discarded (argv may hold a secret). */
function runToExit(deps: BrowserSessionDeps, cmd: string, args: string[]): Promise<number> {
  return new Promise((resolve) => {
    let child: ChildProcess;
    try { child = deps.spawn(cmd, args, { stdio: 'ignore' }); } catch { resolve(-1); return; }
    child.once('error', () => resolve(-1));
    child.once('exit', (code) => resolve(code ?? -1));
  });
}

function startDaemon(deps: BrowserSessionDeps, cmd: string, args: string[], children: ChildProcess[]): void {
  const child = deps.spawn(cmd, args, { stdio: 'ignore' });
  child.once('error', (e: NodeJS.ErrnoException) => deps.log(`[browser-session] ${cmd} failed to start (${e?.code ?? 'error'})`));
  children.push(child);
}

async function runSignin(cfg: BrowserSessionConfig, deps: BrowserSessionDeps): Promise<number> {
  const display = process.env.DISPLAY || ':99';
  const children: ChildProcess[] = [];
  // The password file lives in a private dir (0700, the file 0600 as x11vnc writes it). x11vnc's
  // `-rfbauth` reads it at each authentication, so it stays until the session ends, then goes.
  const secretDir = mkdtempSync(join(tmpdir(), 'vnc-auth-'));
  const passwdFile = join(secretDir, 'passwd');
  const profileDir = deps.makeProfileDir();
  try {
    const stored = await runToExit(deps, 'x11vnc', ['-storepasswd', cfg.vnc_password as string, passwdFile]);
    if (stored !== 0 || !existsSync(passwdFile)) {
      deps.log(`[browser-session] could not store the VNC password (x11vnc exited ${stored})`);
      return 1;
    }
    startDaemon(deps, 'x11vnc', ['-display', display, '-localhost', '-rfbport', String(VNC_PORT), '-forever', '-shared', '-rfbauth', passwdFile], children);
    startDaemon(deps, 'websockify', ['--web', deps.novncDir, String(WEB_PORT), `localhost:${VNC_PORT}`], children);
    try {
      await deps.waitForPort(VNC_PORT, 10_000);
      await deps.waitForPort(WEB_PORT, 10_000);
    } catch (e) {
      deps.log(`[browser-session] the live view did not come up: ${(e as Error).message}`);
      return 1;
    }
    deps.log(`[browser-session] live view ready on :${WEB_PORT}; waiting up to ${Math.round(cfg.timeout_ms / 1000)} s for sign-in`);

    const status = await deps.provisionLogin({
      platform: AUTH_PLATFORM_OF[cfg.platform],
      profileDir,
      timeoutMs: cfg.timeout_ms,
      args: signinBrowserArgs(),
      extraHosts: cfg.extra_hosts ?? [],
    });
    if (!status.loggedIn) {
      deps.log('[browser-session] sign-in not confirmed before the timeout; nothing saved');
      return 1;
    }
    const files = readSessionProfile(profileDir);
    if (!files.length) {
      deps.log('[browser-session] sign-in confirmed but the profile holds no session files; nothing saved');
      return 1;
    }
    const res = await deps.fetch(cfg.save_url as string, {
      method: 'PUT',
      headers: { Authorization: `Bearer ${cfg.token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ files: files.map((f) => ({ path: f.path, data: f.data.toString('base64') })) }),
      signal: AbortSignal.timeout(30_000),
    });
    if (!res.ok) {
      const detail = await res.text().catch(() => '');
      deps.log(`[browser-session] meeting-api refused the profile: HTTP ${res.status} ${detail.slice(0, 200)}`.trim());
      return 1;
    }
    deps.log(`[browser-session] sign-in confirmed; ${files.length} session file(s) saved`);
    return 0;
  } catch (e) {
    deps.log(`[browser-session] sign-in failed: ${(e as Error)?.name ?? 'Error'}: ${(e as Error)?.message ?? ''}`);
    return 1;
  } finally {
    for (const c of children) { try { c.kill('SIGTERM'); } catch { /* gone */ } }
    rmSync(secretDir, { recursive: true, force: true });
    removeProfileDir(profileDir);
  }
}

async function runVerify(cfg: BrowserSessionConfig, deps: BrowserSessionDeps): Promise<number> {
  const profileDir = deps.makeProfileDir();
  let context: BrowserContext | undefined;
  try {
    let status: LoginStatus;
    try {
      const n = await restoreSessionFromUrl(cfg.restore_url as string, cfg.token, profileDir, { fetchImpl: deps.fetch });
      cleanStaleLocks(profileDir);
      deps.log(`[browser-session] restored ${n} session file(s); checking the sign-in`);
      const launched = await deps.launchPersistentBrowser({ dataDir: profileDir, args: getAuthenticatedBrowserArgs() });
      context = launched.context;
      status = await deps.validateLoggedIn(launched.page, AUTH_PLATFORM_OF[cfg.platform]);
    } catch (e) {
      deps.log(`[browser-session] the check could not run: ${(e as Error)?.name ?? 'Error'}: ${(e as Error)?.message ?? ''}`);
      return 1;
    }
    const res = await deps.fetch(cfg.result_url as string, {
      method: 'POST',
      headers: { Authorization: `Bearer ${cfg.token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ logged_in: !!status.loggedIn, detail: String(status.detail ?? '') }),
      signal: AbortSignal.timeout(30_000),
    });
    if (!res.ok) {
      deps.log(`[browser-session] meeting-api refused the check result: HTTP ${res.status}`);
      return 1;
    }
    deps.log(`[browser-session] check done: logged_in=${!!status.loggedIn}`);
    return 0;
  } catch (e) {
    deps.log(`[browser-session] verify failed: ${(e as Error)?.name ?? 'Error'}: ${(e as Error)?.message ?? ''}`);
    return 1;
  } finally {
    if (context) await context.close().catch(() => { /* best-effort */ });
    removeProfileDir(profileDir);
  }
}

/** The browser-session entry: parse VEXA_BROWSER_SESSION and run its mode. Resolves with the exit code. */
export async function runBrowserSession(env: NodeJS.ProcessEnv = process.env, overrides: Partial<BrowserSessionDeps> = {}): Promise<number> {
  const deps: BrowserSessionDeps = { ...defaultDeps(), ...overrides };
  let cfg: BrowserSessionConfig;
  try {
    cfg = parseBrowserSession(env.VEXA_BROWSER_SESSION);
  } catch (e) {
    deps.log(`[browser-session] FATAL ${(e as Error).message}`);
    return 1;
  }
  deps.log(`[browser-session] mode=${cfg.mode} platform=${cfg.platform} session=${cfg.session_id}`);
  return cfg.mode === 'signin' ? runSignin(cfg, deps) : runVerify(cfg, deps);
}
