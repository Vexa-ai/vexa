/** One multipart/form-data body and one authenticated POST: how every recording upload reaches the receiver. */

import http from 'http';
import https from 'https';
import { log } from '../log';

/** One request's time limit. */
const TIMEOUT_MS = 30_000;

/** A form field, or the file part when `filename` is set. */
export interface Part {
  name: string;
  body: Buffer | string;
  filename?: string;
  contentType?: string;
}

export interface MultipartBody { boundary: string; body: Buffer }

/** The receiver answered outside 2xx. Whether another try can pass is decided by isTransientUploadError (retry.ts). */
export class UploadRejected extends Error {
  constructor(public readonly httpStatus: number | undefined, responseBody: string) {
    super(`Upload failed with status ${httpStatus}: ${responseBody}`);
  }
}

/** The parts as one body, and the boundary that separates them. */
export function multipartBody(boundary: string, parts: Part[]): MultipartBody {
  const pieces = parts.flatMap(({ name, body, filename, contentType }) => [
    Buffer.from(`--${boundary}\r\nContent-Disposition: form-data; name="${name}"`
      + (filename === undefined ? '' : `; filename="${filename}"`)
      + (contentType === undefined ? '' : `\r\nContent-Type: ${contentType}`) + '\r\n\r\n'),
    typeof body === 'string' ? Buffer.from(body) : body,
    Buffer.from('\r\n'),
  ]);
  return { boundary, body: Buffer.concat([...pieces, Buffer.from(`--${boundary}--\r\n`)]) };
}

/** POST the body with `Authorization: Bearer <token>` and return the answer, whatever its status.
 *  Throws when no whole answer came: a refused or broken connection, or the time limit. */
export function postMultipart(
  callbackUrl: string, token: string, { boundary, body }: MultipartBody,
): Promise<{ status: number | undefined; text: string }> {
  return new Promise((resolve, reject) => {
    const url = new URL(callbackUrl);
    const req = (url.protocol === 'https:' ? https : http).request({
      hostname: url.hostname,
      port: url.port,
      path: url.pathname,
      method: 'POST',
      timeout: TIMEOUT_MS,
      headers: {
        'Content-Type': `multipart/form-data; boundary=${boundary}`,
        'Content-Length': body.length,
        'Authorization': `Bearer ${token}`,
      },
    }, (res) => {
      let text = '';
      res.on('data', (chunk) => { text += chunk; });
      // A connection lost inside the answer ends in 'error', never in 'end': without this the
      // upload never settles and every later chunk waits behind it.
      res.on('error', reject);
      res.on('end', () => resolve({ status: res.statusCode, text }));
    });
    req.on('timeout', () => {
      req.destroy();
      reject(new Error(`Upload timed out after ${TIMEOUT_MS}ms`));
    });
    req.on('error', (err) => {
      log(`[Recording] Upload error: ${err.message}`);
      reject(err);
    });
    req.end(body);
  });
}
