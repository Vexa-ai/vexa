/**
 * One streamed multipart POST of one part to meeting-api's upload endpoint.
 *
 * The file is piped, never read into memory: a tape is tens of MB and the container is shutting
 * down. The body is preamble, file, epilogue with an exact Content-Length.
 */
import { createReadStream } from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import type { Invocation } from '../config/config.js';
import { TAPE_PARTS, type TapePart } from './parts.js';

/** Deliver one file. Rejects on failure; the caller records it and moves on. */
export type TapeUploader = (part: TapePart, filePath: string, size: number) => Promise<void>;

/**
 * Build the uploader. Authorizes with the session's meeting token, the bot's only credential.
 * `media_type: "signal"` in the metadata routes the file to the tape store, not the recording.
 */
export function streamingTapeUploader(inv: Invocation, url: string, timeoutMs: number): TapeUploader {
  const sessionUid = inv.connectionId ?? '';
  const token = inv.token ?? '';  // the session's MeetingToken — the bot's only credential
  const meetingId = inv.meeting_id ?? 0;

  return (part, filePath, size) => new Promise<void>((resolve, reject) => {
    const boundary = `----VexaSignalTape${Date.now()}${part}`;
    const mediaFormat = TAPE_PARTS[part].format;
    const metadata = JSON.stringify({
      meeting_id: meetingId,
      session_uid: sessionUid,
      media_type: 'signal',
      media_format: mediaFormat,
      part,
      file_size_bytes: size,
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
        if (status >= 200 && status < 300) resolve();
        else reject(new Error(`upload rejected: HTTP ${status}`));
      },
    );

    let settled = false;
    const fail = (e: Error): void => {
      if (settled) return;
      settled = true;
      req.destroy();
      reject(e);
    };
    req.setTimeout(timeoutMs, () => fail(new Error(`upload timed out after ${timeoutMs}ms`)));
    req.on('error', fail);

    req.write(preamble);
    const body = createReadStream(filePath);
    body.on('error', (e) => fail(e instanceof Error ? e : new Error(String(e))));
    body.on('end', () => { if (!settled) req.end(epilogue); });
    body.pipe(req, { end: false });
  });
}
