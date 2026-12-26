/**
 * The live view of the bot's browser: pixels over VNC and noVNC on Linux, control over CDP anywhere.
 * A person or an agent uses it to watch a join and to clear what automation cannot (a captcha).
 *
 * The bot already draws on display :99; this only exposes that display. It starts no browser.
 */
import { spawn } from "child_process";
import { existsSync } from "fs";
import { log } from "../_host";

let vncStarted = false;

/** True once a debug session has opened the live view: only then can a person act on the bot's page. */
export const personCanStepIn = (): boolean => vncStarted;

/**
 * Lazily start VNC stack on the existing Xvfb :99 display.
 * Meeting bots already render to :99 — this just exposes it.
 */
export async function startVncStack(): Promise<void> {
  if (vncStarted) return;

  // Platform guard: VNC exposes an X11 display. On a non-Linux host (a
  // contributor's macOS laptop) there is no Xvfb :99 — but the join layer there
  // runs HEADED Chromium, so a real window is already visible and VNC is moot.
  // Spawning x11vnc on macOS throws ENOENT, so it is skipped.
  const display = process.env.DISPLAY;
  if (process.platform !== 'linux' || !display) {
    log(`[Debug] VNC skipped (platform=${process.platform}, DISPLAY=${display || 'unset'}) — headed browser is directly visible; attach the agent over CDP instead.`);
    vncStarted = true; // mark done so we don't retry
    return;
  }

  log(`[Debug] Starting VNC stack on ${display}`);

  // spawn() failures surface as an async 'error' event; without a listener Node
  // throws and kills the bot. Attach a tolerant handler on each child.
  const safeSpawn = (cmd: string, args: string[]) => {
    try {
      const child = spawn(cmd, args, { stdio: 'ignore', detached: true });
      child.once('error', (e: any) => log(`[Debug] ${cmd} unavailable (${e?.code || e?.message}) — continuing`));
      child.unref();
    } catch (e: any) {
      log(`[Debug] ${cmd} spawn failed (${e?.message}) — continuing`);
    }
  };

  // x11vnc — expose existing Xvfb display, to this machine only: there is no password
  safeSpawn('x11vnc', ['-display', display, '-forever', '-nopw', '-shared', '-localhost', '-rfbport', '5900']);

  // websockify — bridge VNC to WebSocket for noVNC
  const novncDir = '/usr/share/novnc';
  const wsArgs = existsSync(novncDir)
    ? ['--web', novncDir, '6080', 'localhost:5900']
    : ['6080', 'localhost:5900'];
  safeSpawn('websockify', wsArgs);

  // Wait for VNC port to be ready (up to 3s)
  await waitForPort(5900, 3000);
  vncStarted = true;
  log('[Debug] VNC stack started — port 5900 (VNC), 6080 (noVNC web)');
}

/**
 * Public, escalation-INDEPENDENT debug entry. This is the un-gating the joining
 * layer needs: a dev (or the agent) can turn on the live view for a HEALTHY
 * join, not only when the bot gets stuck. Pixels via VNC/noVNC (Linux), control
 * via CDP (any platform). Returns the endpoints so a runner can print them.
 */
export async function startDebugView(): Promise<{ vncUrl?: string; novncUrl?: string; cdpUrl: string }> {
  await startVncStack();
  const onLinux = process.platform === 'linux' && !!process.env.DISPLAY;
  return {
    vncUrl: onLinux ? 'vnc://localhost:5900' : undefined,
    novncUrl: onLinux ? 'http://localhost:6080/vnc.html' : undefined,
    cdpUrl: 'http://localhost:9222', // Playwright connectOverCDP target
  };
}

// ---- internal helpers ----

function waitForPort(port: number, timeoutMs: number): Promise<void> {
  return new Promise((resolve) => {
    const start = Date.now();
    const check = () => {
      const net = require('net');
      const socket = new net.Socket();
      socket.setTimeout(200);
      socket.once('connect', () => {
        socket.destroy();
        resolve();
      });
      socket.once('error', () => {
        socket.destroy();
        if (Date.now() - start < timeoutMs) {
          setTimeout(check, 200);
        } else {
          log('[Escalation] VNC port wait timed out — continuing anyway');
          resolve();
        }
      });
      socket.once('timeout', () => {
        socket.destroy();
        if (Date.now() - start < timeoutMs) {
          setTimeout(check, 200);
        } else {
          resolve();
        }
      });
      socket.connect(port, '127.0.0.1');
    };
    check();
  });
}
