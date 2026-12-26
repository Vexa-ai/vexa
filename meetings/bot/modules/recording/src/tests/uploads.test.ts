/**
 * What RecordingService posts, against the recording.v1 upload goldens that meeting-api's tests read too.
 * The real multipart request is received by a local server and parsed as a form.
 */
import * as fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import * as path from 'node:path';
import { isDeepStrictEqual } from 'node:util';
import { RecordingService } from '../deliver/recording-service';
import { setLoggers } from '../log';

setLoggers({ log: () => undefined, logJSON: () => undefined });

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const GOLDEN = path.join(__dirname, '..', 'contracts', 'golden', 'uploads');
const golden = (name: string): any => JSON.parse(fs.readFileSync(path.join(GOLDEN, `${name}.json`), 'utf8'));

/** One request's parts, laid out as a golden is. */
async function asGolden(req: http.IncomingMessage, body: Buffer): Promise<unknown> {
  const form = await new Response(new Uint8Array(body), { headers: { 'content-type': String(req.headers['content-type']) } }).formData();
  const fields: Record<string, string> = {};
  let metadata: unknown;
  let file: unknown;
  for (const [name, value] of form as any) {
    if (name === 'metadata') metadata = JSON.parse(typeof value === 'string' ? value : await value.text());
    else if (typeof value === 'string') fields[name] = value;
    else file = { filename: value.name, content_type: value.type, body: await value.text() };
  }
  return { path: req.url, fields, metadata, file };
}

async function main(): Promise<void> {
  let received: unknown;
  let auth: string | undefined;
  const server = http.createServer((req, res) => {
    const parts: Buffer[] = [];
    req.on('data', (d: Buffer) => parts.push(d));
    req.on('end', async () => {
      auth = req.headers.authorization;
      received = await asGolden(req, Buffer.concat(parts)).catch((e: Error) => `unreadable: ${e.message}`);
      res.writeHead(200); res.end('{}');
    });
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
  const origin = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;

  for (const name of ['chunk', 'chunk-final']) {
    const g = golden(name);
    const m = g.metadata;
    const service = new RecordingService(m.meeting_id, m.session_uid, m.sample_rate, m.channels);
    await service.uploadChunk(origin + g.path, 'meeting-token', Buffer.from(g.file.body), m.chunk_seq, m.is_final,
      m.format, m.capture_started_at_ms, { parts: m.parts, gaps: m.gaps });
    check(`${name}: posted as the golden`, isDeepStrictEqual(received, g), JSON.stringify(received));
    check(`${name}: authorized by the session's token`, auth === 'Bearer meeting-token', String(auth));
  }
  {
    const g = golden('hls-playlist');
    const m = g.metadata;
    const service = new RecordingService(1, m.session_uid);
    await service.uploadHlsFile(origin + g.path, 'meeting-token', Buffer.from(g.file.body), m.name, m.is_final, m.capture_started_at_ms);
    check('hls-playlist: posted as the golden', isDeepStrictEqual(received, g), JSON.stringify(received));
  }

  server.closeAllConnections(); server.close();
  if (failed) { console.error(`\n❌ uploads: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ uploads: every upload is the one the contract states.');
}

void main();
