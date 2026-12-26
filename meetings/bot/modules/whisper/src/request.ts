/** One window as an HTTP request: the multipart form, and one attempt at sending it. */

import { randomUUID } from 'node:crypto';
import { request as httpRequest } from 'node:http';
import { request as httpsRequest } from 'node:https';
import type { AudioFormat } from './audio-body.js';
import type { ResolvedConfig, TranscribeOptions } from './config.js';
import { TranscriptionError, classifyHttp } from './faults.js';
import { postAudio } from './post-audio.js';
import { parseRetryAfter } from './stt-gate.js';
import { SsrfError, guardedLookup, validateUrl } from './url-guard.js';

/** How the form is written. A service that refuses one way is asked the next (`transcription-client.ts`). */
export interface FormShape {
  audioFormat: AudioFormat;
  responseFormat: 'verbose_json' | 'json';
  /** Word times: the plain field, the OpenAI array, or not asked for. */
  granularities: 'plain' | 'array' | 'none';
}

/** One request, exactly as every attempt puts it on the wire. */
export interface SttRequest { headers: Record<string, string>; body: Buffer }

/** Write the request for `audio`, already encoded as `shape.audioFormat`. Its `Idempotency-Key` names one request:
 *  every retry within one transcribe call sends the same key, and a window its caller sends again gets a new one. A
 *  hosted API may require the header; the transcription service in meetings/transcription does not read it, so a
 *  retry after a timeout is transcribed again there. */
export function writeRequest(
  config: ResolvedConfig, shape: FormShape, audio: Buffer,
  { language, prompt, task }: { language?: string; prompt?: string; task?: TranscribeOptions['task'] },
): SttRequest {
  const boundary = `----FormBoundary${Date.now().toString(36)}`;
  const parts: Buffer[] = [];
  const field = (name: string, value: string | number): void => {
    parts.push(Buffer.from(`--${boundary}\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}\r\n`));
  };

  parts.push(Buffer.from(`--${boundary}\r\n`
    + `Content-Disposition: form-data; name="file"; filename="audio.${shape.audioFormat}"\r\n`
    + `Content-Type: audio/${shape.audioFormat}\r\n\r\n`), audio, Buffer.from('\r\n'));
  field('model', config.model);
  field('response_format', shape.responseFormat);
  if (language) field('language', language);
  if (task === 'translate') field('task', task);
  if (shape.granularities === 'plain') field('timestamp_granularities', 'word');
  if (shape.granularities === 'array') {
    field('timestamp_granularities[]', 'segment');   // asked for words alone, a service answers without segments
    field('timestamp_granularities[]', 'word');
  }
  if (config.maxSpeechDurationSec !== undefined) field('max_speech_duration_s', config.maxSpeechDurationSec);
  if (config.minSilenceDurationMs !== undefined) field('min_silence_duration_ms', config.minSilenceDurationMs);
  const fullPrompt = [config.initialPrompt, prompt].filter(Boolean).join(' ');
  if (fullPrompt) field('prompt', fullPrompt);
  if (config.hotwords) field('hotwords', config.hotwords);
  parts.push(Buffer.from(`--${boundary}--\r\n`));

  return {
    headers: {
      'Content-Type': `multipart/form-data; boundary=${boundary}`,
      'Idempotency-Key': randomUUID(),
      ...(config.apiToken ? { Authorization: `Bearer ${config.apiToken}` } : {}),
    },
    body: Buffer.concat(parts),
  };
}

/** Send the request once and return the service's JSON. An answer that is not 2xx is thrown as its fault, and
 *  the request is aborted after `timeoutMs`. */
export async function sendRequest(config: ResolvedConfig, { headers, body }: SttRequest, timeoutMs: number): Promise<any> {
  const deadline = new AbortController();
  const timer = setTimeout(() => deadline.abort(), timeoutMs);
  try {
    const answer = config.publicOnly
      ? await guardedPost(config, headers, body, deadline.signal)
      : await postAudio(config.serviceUrl, { headers, body, signal: deadline.signal });
    if (answer.ok) return await answer.json();
    const detail = await answer.text().catch(() => 'Unable to read error response');
    throw classifyHttp(answer.status, detail, parseRetryAfter(answer.headers?.get?.('retry-after')));
  } finally {
    clearTimeout(timer);
  }
}

/** The part of `Response` that `sendRequest` reads. */
interface HttpAnswer {
  ok: boolean;
  status: number;
  headers: { get(name: string): string | null };
  text(): Promise<string>;
  json(): Promise<unknown>;
}

/** POST to an endpoint a customer chose: the address is checked as written, the socket is dialled at the address
 *  the lookup checked, and a redirect is an answer, not a hop. A refusal is a `bad_request` fault. */
async function guardedPost(config: ResolvedConfig, headers: Record<string, string>, body: Buffer, signal: AbortSignal): Promise<HttpAnswer> {
  const refused = (e: Error): TranscriptionError =>
    new TranscriptionError('bad_request', undefined, `customer endpoint refused: ${e.message}`, false);
  try {
    await validateUrl(config.serviceUrl, { resolve: false, what: 'transcription endpoint' });
  } catch (e) {
    throw e instanceof SsrfError ? refused(e) : e;
  }
  const url = new URL(config.serviceUrl);
  const send = url.protocol === 'https:' ? httpsRequest : httpRequest;
  return new Promise((resolve, reject) => {
    const request = send(url, {
      method: 'POST', headers: { ...headers, 'Content-Length': String(body.length) }, signal,
      lookup: guardedLookup(config.resolveHost) as any,
    }, (response) => {
      const chunks: Buffer[] = [];
      response.on('data', (chunk: Buffer) => chunks.push(chunk));
      response.on('error', reject);
      response.on('end', () => {
        const raw = Buffer.concat(chunks).toString('utf8');
        const status = response.statusCode ?? 0;
        resolve({
          ok: status >= 200 && status < 300, status,
          headers: { get: (name) => {
            const value = response.headers[name.toLowerCase()];
            return value === undefined ? null : Array.isArray(value) ? value.join(', ') : String(value);
          } },
          text: async () => raw, json: async () => JSON.parse(raw),
        });
      });
    });
    request.on('error', (e: NodeJS.ErrnoException) => reject(e.code === 'EVEXAREFUSED' ? refused(e) : e));
    request.end(body);
  });
}
