/**
 * The way to a LiveKit server that belongs to the user and not to this deployment.
 *
 * The client library resolves the server's name itself, follows its redirects and connects wherever the server says.
 * With somebody else's server that could lead into the network the bot runs in. So the library talks to a listener on
 * this machine's loopback, and the listener alone connects to the server: over TLS, to an address it checked, with no
 * redirect followed, and with every message of the server read first (`livekit-signal-filter.ts`).
 *
 * The rule for an address is that of every address a user gives (`url-guard.ts`): public only, or admitted by the
 * operator (`VEXA_MEETING_HOST_ALLOW`). It holds for connections the library opens. A media server that can already
 * reach the bot may still open one from its side; it then has to know the credentials of this one connection.
 */
import { createServer, type ClientRequestArgs, type IncomingMessage } from 'node:http';
import { isIP, type AddressInfo } from 'node:net';
import type { Duplex } from 'node:stream';
import WebSocket, { WebSocketServer, type ClientOptions } from 'ws';
import {
  SsrfError, allowanceAdmitsHost, allowanceAdmitsIp, isBlockedHostname, isBlockedIp, literalAddress, parseAllowance,
  resolveHost, type OperatorAllowance, type Resolver,
} from '@vexa/transcribe-whisper';
import { filterSignal, type AdmitAddress } from './livekit-signal-filter.js';

const HANDSHAKE_MS = 10_000;
const MAX_MESSAGE_BYTES = 4 * 1024 * 1024;

export interface GuardedServer {
  /** What the client library is given in place of the server's address. */
  url: string;
  close(): Promise<void>;
}

export type DialOptions = ClientOptions & Pick<ClientRequestArgs, 'lookup'>;

export interface GuardedOptions {
  /** The server's address, wss:// only. */
  url: string;
  /** invocation.v1 `meetingHostAllow`. */
  allow?: string[];
  resolver?: Resolver;
  /** Opens the connection to the server. */
  dial?: (url: string, options: DialOptions) => WebSocket;
  log?: (m: string) => void;
}

/** Every address of `host`, or an error when one of them may not be reached. */
async function addressesOf(host: string, allow: OperatorAllowance, resolver: Resolver): Promise<string[]> {
  const refused = 'the LiveKit server cannot be on an internal or private network';
  const named = allowanceAdmitsHost(allow, host);
  if (!literalAddress(host) && isBlockedHostname(host) && !named) throw new SsrfError(refused);
  const found = isIP(host) ? [host] : await resolver(host);
  if (!found.length) throw new SsrfError('the LiveKit server\'s name could not be resolved');
  if (found.some((ip) => isBlockedIp(ip) && !allowanceAdmitsIp(allow, ip, host))) throw new SsrfError(refused);
  return found;
}

export async function guardLiveKitServer(opts: GuardedOptions): Promise<GuardedServer> {
  const log = opts.log ?? (() => {});
  const dial = opts.dial ?? ((url, options) => new WebSocket(url, options));
  const resolver = opts.resolver ?? resolveHost;
  const server = new URL(opts.url);
  if (server.protocol !== 'wss:') throw new SsrfError('the address of the LiveKit server must be wss://');
  const host = server.hostname.replace(/^\[|\]$/g, '');
  const base = `wss://${server.host}${server.pathname.replace(/\/$/, '')}`;
  const allow = parseAllowance(opts.allow ?? [], 'meetingHostAllow');
  /** The addresses the server itself was reached at: its media usually comes from there. */
  const reached = new Set<string>();
  const admit: AdmitAddress = (ip) => isIP(ip) !== 0 && (!isBlockedIp(ip) || reached.has(ip) || allowanceAdmitsIp(allow, ip));

  // The library asks over HTTP why a connection failed. It learns the status from the refused upgrade already.
  const http = createServer((_req, res) => { res.writeHead(200).end(); });
  const local = new WebSocketServer({ noServer: true, perMessageDeflate: false, maxPayload: MAX_MESSAGE_BYTES });
  const open = new Set<WebSocket>();

  const refuse = (socket: Duplex, status: number) => socket.end(`HTTP/1.1 ${status} Refused\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);

  const connect = async (req: IncomingMessage, socket: Duplex, head: Buffer) => {
    const found = await addressesOf(host, allow, resolver);
    for (const ip of found) reached.add(ip);
    const pinned = found.map((address) => ({ address, family: isIP(address) }));
    const far = dial(base + (req.url ?? ''), {
      headers: req.headers.authorization ? { authorization: req.headers.authorization } : {},
      lookup: ((_host: string, options: { all?: boolean } | undefined, done: (...a: unknown[]) => void) =>
        (options?.all ? done(null, pinned) : done(null, pinned[0].address, pinned[0].family))) as never,
      followRedirects: false, handshakeTimeout: HANDSHAKE_MS, perMessageDeflate: false, maxPayload: MAX_MESSAGE_BYTES,
    });
    open.add(far);
    far.on('close', () => open.delete(far));
    /** What the server sends before the library's side stands waits here. */
    let near: WebSocket | undefined;
    let order: Promise<void> = Promise.resolve();
    const end = () => { far.terminate(); near?.terminate(); };
    socket.on('close', () => { if (!near) far.terminate(); });

    far.on('unexpected-response', (_r, res) => {
      res.resume();
      refuse(socket, res.statusCode && res.statusCode >= 400 ? res.statusCode : 502);
      far.terminate();
    });
    far.on('error', (e) => {
      if (near) { end(); return; }
      log(`[bot] call: no connection to the user's LiveKit server: ${(e as NodeJS.ErrnoException).code ?? 'it did not answer as one'}`);
      refuse(socket, 502);
    });
    far.on('open', () => {
      local.handleUpgrade(req, socket, head, (ws) => {
        near = ws;
        open.add(ws);
        ws.on('close', () => { open.delete(ws); far.close(); });
        ws.on('error', end);
        ws.on('message', (data, binary) => { if (far.readyState === WebSocket.OPEN) far.send(data, { binary }); });
      });
    });
    far.on('message', (data, binary) => {
      if (!binary) return;                       // the library speaks binary only
      order = order.then(async () => {
        const kept = await filterSignal(data as Buffer, admit);
        if (kept.length && near?.readyState === WebSocket.OPEN) near.send(kept);
      }).catch((e) => { log(`[bot] call: the user's LiveKit server sent a message that is not passed on: ${String(e)}`); end(); });
    });
    far.on('close', () => { void order.then(() => near?.close()); });
  };

  http.on('upgrade', (req, socket, head) => {
    socket.on('error', () => { /* the library went away */ });
    connect(req, socket, head).catch((e) => {
      log(`[bot] call: the user's LiveKit server is not reached: ${e instanceof SsrfError ? e.message : 'connection failed'}`);
      refuse(socket, 502);
    });
  });
  await new Promise<void>((resolve, reject) => { http.once('error', reject); http.listen(0, '127.0.0.1', resolve); });

  return {
    url: `ws://127.0.0.1:${(http.address() as AddressInfo).port}`,
    async close() {
      for (const ws of open) ws.terminate();
      local.close();
      http.closeAllConnections();
      await new Promise<void>((resolve) => http.close(() => resolve()));
    },
  };
}
