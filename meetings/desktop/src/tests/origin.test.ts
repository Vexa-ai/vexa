/**
 * L3: which pages the desktop answers. It has no sign-in, so a site open in the same browser must get
 * nothing: no HTTP answer, no /ws, no /ingest. The extension, a page of this machine and a program do.
 * Run: npx tsx src/tests/origin.test.ts
 */
import * as http from 'node:http';
import { WebSocket } from 'ws';
import { mayAsk } from '../access.js';
import { startDesktop } from '../desktop.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };

const get = (port: number, headers: Record<string, string>, method = 'GET') =>
  new Promise<{ code: number; allow?: string }>((res, rej) => {
    http.request({ host: '127.0.0.1', port, path: '/bots', method, headers }, (r) => {
      r.resume();
      res({ code: r.statusCode ?? 0, allow: r.headers['access-control-allow-origin'] });
    }).on('error', rej).end();
  });

const opens = (url: string, headers: Record<string, string>) => new Promise<boolean>((res) => {
  const ws = new WebSocket(url, { headers });
  ws.on('open', () => { ws.close(); res(true); });
  ws.on('error', () => res(false));
});

const EXTENSION = 'chrome-extension://abcdefghijklmnopabcdefghijklmnop';
const SITE = 'https://site.example.test';

async function main() {
  const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true });
  const g = desk.gatewayPort, i = desk.ingestPort;
  try {
    for (const [name, origin] of [['the extension', EXTENSION], ['a page of this machine', 'http://localhost:5173']]) {
      const r = await get(g, { Origin: origin });
      check(`${name} reads`, r.code === 200 && r.allow === origin, JSON.stringify(r));
      check(`${name} opens /ws and /ingest`,
        await opens(`ws://127.0.0.1:${g}/ws`, { Origin: origin }) && await opens(`ws://127.0.0.1:${i}/ingest`, { Origin: origin }));
      check(`${name} passes the preflight`, (await get(g, { Origin: origin }, 'OPTIONS')).code === 204);
    }
    check('a program (no Origin) reads', (await get(g, {})).code === 200);
    check('a program opens /ws', await opens(`ws://127.0.0.1:${g}/ws`, {}));
    for (const [name, origin] of [['another site', SITE], ['a page with no origin of its own', 'null']]) {
      const r = await get(g, { Origin: origin });
      check(`${name} is refused`, r.code === 403 && r.allow === undefined, JSON.stringify(r));
      check(`${name} fails the preflight`, (await get(g, { Origin: origin }, 'OPTIONS')).code === 403);
      check(`${name} opens neither /ws nor /ingest`,
        !(await opens(`ws://127.0.0.1:${g}/ws`, { Origin: origin })) && !(await opens(`ws://127.0.0.1:${i}/ingest`, { Origin: origin })));
    }
    check('a site name pointed at this machine is refused', (await get(g, { Host: `site.example.test:${g}` })).code === 403);
  } finally { await desk.close(); }

  // Opened to the network on purpose: its own page at that address, still no other site.
  const lan = '192.0.2.7:8056';
  check('opened to the network: read by its address', mayAsk(undefined, lan, '0.0.0.0'));
  check('opened to the network: its own page', mayAsk(`http://${lan}`, lan, '0.0.0.0'));
  check('opened to the network: another site is refused', !mayAsk(SITE, lan, '0.0.0.0'));

  if (failed) { console.error(`\n❌ origin (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ origin (L3): the extension, this machine and programs are answered; pages of other sites are not.');
  process.exit(0);
}

main().catch((e) => { console.error(e); process.exit(1); });
