/**
 * One POST of audio, repeated where a redirect asks for the same request again.
 *
 * `fetch` cannot be left to do this. On Node before 24.15 it takes the body's memory for the first request and
 * then throws on a 307 or 308, so the audio is lost. And it would follow a redirect to any host with the audio.
 */

/** As many hops as `fetch` itself follows. */
const MAX_REDIRECTS = 20;

/** POST `body` and return the answer. A 307 or 308 inside the service's own address is followed with the same
 *  body and headers. Any other redirect is returned as the answer: following it would drop the audio (301, 302,
 *  303) or hand it to another host. */
export async function postAudio(
  address: string, init: { headers: Record<string, string>; body: Buffer; signal: AbortSignal },
): Promise<Response> {
  let url = address;
  let headers = init.headers;
  for (let hop = 0; ; hop++) {
    const response = await fetch(url, { ...init, headers, method: 'POST', redirect: 'manual' });
    const next = hop < MAX_REDIRECTS ? repeatAt(url, response) : null;
    if (!next) return response;
    await response.body?.cancel();
    if (next.origin !== new URL(url).origin) headers = withoutKey(headers);
    url = next.href;
  }
}

/** Where the same request goes next, or null when the answer is not a redirect to follow. */
function repeatAt(from: string, { status, headers }: Response): URL | null {
  if (status !== 307 && status !== 308) return null;
  const location = headers.get('location');
  if (!location || !URL.canParse(location, from)) return null;
  const [old, next] = [new URL(from), new URL(location, from)];
  const toHttps = old.protocol === 'http:' && next.protocol === 'https:'
    && old.hostname === next.hostname && !old.port && !next.port;
  return next.origin === old.origin || toHttps ? next : null;
}

/** The key stays with the origin it was given for, as `fetch` keeps it. */
function withoutKey(headers: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(headers).filter(([name]) => name.toLowerCase() !== 'authorization'));
}
