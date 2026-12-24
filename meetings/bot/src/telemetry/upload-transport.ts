/**
 * One streamed multipart POST of one part to meeting-api's upload endpoint.
 *
 * The file is piped, never read into memory: a tape is tens of MB and the container is shutting
 * down. The body is preamble, file, epilogue with an exact Content-Length.
 */
import { createReadStream } from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import type { Invocation } from '../config/index.js';
import { TAPE_PARTS, type TapePart } from './parts.js';

/** Deliver the first `size` bytes of one file: a file beside the sound may be growing. Rejects on failure, and when
 *  `signal` aborts; the caller records it and moves on. `part` is a `TapePart`, or numbered sound (`rolling.ts`). */
export type TapeUploader = (part: string, filePath: string, size: number, signal?: AbortSignal) => Promise<void>;

const UPLOAD_PATH = '/internal/recordings/upload';
const SETTLE_PATH = '/internal/recordings/signal/settle';
const SETTLE_TIMEOUT_MS = 10_000;

/** Where the last word on a tape in parts goes, beside the upload address; undefined when that is not the address we know. */
export function settleUrl(uploadUrl: string | undefined): string | undefined {
  if (!uploadUrl || !URL.canParse(uploadUrl)) return undefined;
  const u = new URL(uploadUrl);
  if (!u.pathname.endsWith(UPLOAD_PATH)) return undefined;
  u.pathname = u.pathname.slice(0, -UPLOAD_PATH.length) + SETTLE_PATH;
  u.search = '';
  return u.toString();
}

/** Tell the server what becomes of the parts it has of this session's tape: `keep`, the meeting is over and nobody said
 *  no; otherwise it deletes them and takes no more. Answers with what the server then says of it. A meeting that it does not know any more is deleted already; a
 *  server that does not know the address (its 404 says just that) has done nothing. */
export async function requestSettlement(inv: Invocation, url: string, keep: boolean): Promise<string> {
  const res = await fetch(url, {
    method: 'POST',
    headers: { Authorization: `Bearer ${inv.token ?? ''}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_uid: inv.connectionId ?? '', keep }),
    signal: AbortSignal.timeout(SETTLE_TIMEOUT_MS),
  });
  const answer = await res.text();
  const gone = res.status === 404 && answer.includes('"detail"') && !/"detail":\s*"Not Found"/.test(answer);
  if (!res.ok && !gone) throw new Error(`rejected: HTTP ${res.status}`);
  return /"status":\s*"(\w+)"/.exec(answer)?.[1] ?? 'deleted';
}

/**
 * Build the uploader. Authorizes with the session's meeting token, the bot's only credential.
 * `media_type: "signal"` in the metadata routes the file to the tape store, not the recording. `canSayNo` tells the
 * server whether it may keep a tape in parts whose bot is never heard of again.
 */
export function streamingTapeUploader(
  inv: Invocation, url: string, timeoutMs: number, { canSayNo }: { canSayNo?: () => boolean } = {},
): TapeUploader {
  const sessionUid = inv.connectionId ?? '';
  const token = inv.token ?? '';  // the session's MeetingToken — the bot's only credential
  const meetingId = inv.meeting_id ?? 0;

  return (part, filePath, size, signal) => new Promise<void>((resolve, reject) => {
    const boundary = `----VexaSignalTape${Date.now()}${part}`;
    const mediaFormat = TAPE_PARTS[part as TapePart]?.format ?? 'jsonl';
    const metadata = JSON.stringify({
      meeting_id: meetingId,
      session_uid: sessionUid,
      media_type: 'signal',
      media_format: mediaFormat,
      part,
      file_size_bytes: size,
      ...(canSayNo && { can_say_no: canSayNo() }),
    });
    const preamble = Buffer.from(
      `--${boundary}\r\nContent-Disposition: form-data; name="metadata"\r\n` +
      `Content-Type: application/json\r\n\r\n${metadata}\r\n` +
      `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${part}.${mediaFormat}"\r\n` +
      `Content-Type: ${mediaFormat === 'txt' ? 'text/plain; charset=utf-8' : 'application/x-ndjson'}\r\n\r\n`,
    );
    const epilogue = Buffer.from(`\r\n--${boundary}--\r\n`);

    let target: URL;
    try {
      target = new URL(url);
    } catch (e) {
      reject(new Error(`bad recordingUploadUrl ${url}: ${String(e)}`));
      return;
    }
    const transport = target.protocol === 'https:' ? https : http;
    const req = transport.request(
      {
        protocol: target.protocol,
        hostname: target.hostname,
        port: target.port || (target.protocol === 'https:' ? 443 : 80),
        path: `${target.pathname}${target.search}`,
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': `multipart/form-data; boundary=${boundary}`,
          'Content-Length': String(preamble.length + size + epilogue.length),
        },
      },
      (res) => {
        // Drain the body either way — an undrained response keeps the socket (and the process) alive
        // past the point the teardown expects to be done.
        res.resume();
        const status = res.statusCode ?? 0;
        signal?.removeEventListener('abort', onAbort);
        if (status >= 200 && status < 300) resolve();
        else reject(new Error(`upload rejected: HTTP ${status}`));
      },
    );

    let settled = false;
    const fail = (e: Error): void => {
      if (settled) return;
      settled = true;
      signal?.removeEventListener('abort', onAbort);
      req.destroy();
      reject(e);
    };
    req.setTimeout(timeoutMs, () => fail(new Error(`upload timed out after ${timeoutMs}ms`)));
    req.on('error', fail);
    const onAbort = (): void => fail(new Error('upload stopped'));
    if (signal?.aborted) { onAbort(); return; }
    signal?.addEventListener('abort', onAbort);

    req.write(preamble);
    const body = createReadStream(filePath, { end: size - 1 });
    body.on('error', (e) => fail(e instanceof Error ? e : new Error(String(e))));
    body.on('end', () => { if (!settled) req.end(epilogue); });
    body.pipe(req, { end: false });
  });
}
