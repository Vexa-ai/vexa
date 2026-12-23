/**
 * The debug port of a remote browser answers on its own machine and on no other address.
 *
 * Whoever attaches to the port holds everything the browser is signed in to. A real Chromium is
 * launched with getBrowserSessionArgs(), only its port number replaced by a free one, and then:
 *  1. a program on the same machine attaches over the port and drives the page;
 *  2. a connection that names a web page's origin is refused, and so is one a page opens itself:
 *     a browser always names the origin of the page, a program such as Playwright names none;
 *  3. every other IPv4 address of the machine refuses the connection; a plain listener on all
 *     addresses answers there, so a refusal is the browser's and not the network's.
 * Some Chromium versions listen on 127.0.0.1 whatever address the flags name, so the flag itself is
 * checked in auth.smoke.test.ts. Skipped where Chromium cannot start.
 */
import { mkdtempSync, rmSync } from 'fs';
import { get } from 'http';
import { connect, createServer, type AddressInfo } from 'net';
import { networkInterfaces, tmpdir } from 'os';
import { join } from 'path';
import { chromium } from 'playwright';
import { getBrowserSessionArgs } from '../args';
import { launchPersistentBrowser } from '../browser';

let failed = 0;
const check = (name: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : `: ${detail}`}`);
  if (!ok) failed++;
};

/** A port nothing listens on, so that the test does not meet a browser that already holds 9222. */
function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once('error', reject);
    server.listen(0, '0.0.0.0', () => {
      const { port } = server.address() as AddressInfo;
      server.close(() => resolve(port));
    });
  });
}

/** Whether a TCP connection to `host:port` opens. */
function answers(host: string, port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const socket = connect({ host, port, timeout: 2000 });
    const done = (open: boolean) => { socket.destroy(); resolve(open); };
    socket.once('connect', () => done(true));
    socket.once('timeout', () => done(false));
    socket.once('error', () => done(false));
  });
}

/** The machine's IPv4 addresses, loopback left out, on which a listener on all addresses answers. */
async function reachableAddresses(): Promise<string[]> {
  const all = Object.values(networkInterfaces()).flat()
    .filter((i) => i && i.family === 'IPv4' && !i.internal).map((i) => i!.address);
  const server = createServer((socket) => socket.destroy());
  await new Promise<void>((resolve) => server.listen(0, '0.0.0.0', resolve));
  const { port } = server.address() as AddressInfo;
  const reachable: string[] = [];
  for (const host of all) if (await answers(host, port)) reachable.push(host);
  server.close();
  return reachable;
}

/** The status the browser answers to a WebSocket handshake on its debug port, with or without an Origin. */
function handshake(port: number, path: string, origin?: string): Promise<number> {
  return new Promise((resolve, reject) => {
    const request = get({
      host: '127.0.0.1', port, path,
      agent: false, // a connection of its own: the browser closes the one it refused
      headers: {
        Connection: 'Upgrade', Upgrade: 'websocket', 'Sec-WebSocket-Version': '13',
        'Sec-WebSocket-Key': Buffer.alloc(16).toString('base64'), ...(origin ? { Origin: origin } : {}),
      },
    });
    request.once('upgrade', (response, socket) => { socket.destroy(); resolve(response.statusCode ?? 0); });
    request.once('response', (response) => { response.resume(); resolve(response.statusCode ?? 0); });
    request.once('error', reject);
  });
}

async function run(headless: boolean): Promise<void> {
  const mode = headless ? 'headless' : 'headed';
  const port = await freePort();
  const args = getBrowserSessionArgs()
    .map((a) => (a.startsWith('--remote-debugging-port=') ? `--remote-debugging-port=${port}` : a));
  const dataDir = mkdtempSync(join(tmpdir(), 'vexa-debug-port-'));
  let launched: Awaited<ReturnType<typeof launchPersistentBrowser>>;
  try {
    launched = await launchPersistentBrowser({ dataDir, args, headless });
  } catch (e) {
    console.log(`  ⚠️ SKIP ${mode}: Chromium does not start here: ${(e as Error).message?.split('\n')[0]}`);
    rmSync(dataDir, { recursive: true, force: true });
    return;
  }
  try {
    const attached = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
    const page = attached.contexts()[0].pages()[0];
    await page.goto('data:text/html,<title>driven over the port</title>');
    check(`${mode}: a program on the same machine attaches and drives the page`,
      await launched.page.title() === 'driven over the port', await launched.page.title());
    await attached.close();

    const version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json() as { webSocketDebuggerUrl: string };
    const debugUrl = version.webSocketDebuggerUrl;
    const path = new URL(debugUrl).pathname;
    const plain = await handshake(port, path);
    check(`${mode}: a connection without an origin is accepted`, plain === 101, `status ${plain}`);
    for (const origin of ['https://page.example', `http://127.0.0.1:${port}`]) {
      const status = await handshake(port, path, origin);
      check(`${mode}: a connection from the origin ${origin.replace(String(port), '<port>')} is refused`, status === 403, `status ${status}`);
    }
    const fromPage = await launched.page.evaluate((url) => new Promise<string>((resolve) => {
      const socket = new WebSocket(url);
      socket.onopen = () => resolve('open');
      socket.onerror = () => resolve('refused');
    }), debugUrl);
    check(`${mode}: a page of the browser itself cannot open the port`, fromPage === 'refused', fromPage);

    const others = await reachableAddresses();
    if (others.length === 0) console.log(`  ⚠️ SKIP ${mode}: this machine has no other address to try`);
    const open: string[] = [];
    for (const host of others) if (await answers(host, port)) open.push(host);
    if (others.length > 0) {
      check(`${mode}: the port refuses all ${others.length} other address(es)`, open.length === 0, `${open.length} answered`);
    }
  } finally {
    await launched.context.close();
    rmSync(dataDir, { recursive: true, force: true });
  }
}

async function main(): Promise<void> {
  await run(true);
  if (process.env.DISPLAY) await run(false);
  else console.log('  ⚠️ SKIP headed: no display');
  console.log(failed ? `❌ FAIL: ${failed}` : '✅ PASS debug port');
  process.exit(failed ? 1 : 0);
}

main().catch((e) => { console.error('❌ FAIL:', e); process.exit(1); });
