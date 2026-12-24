import { execFile, execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import tls from "node:tls";
import { NextRequest } from "next/server";
import { build } from "vite";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined, set: vi.fn() }) }));

import { GET as health } from "@/app/api/health/route";
import { POST as sendLink } from "@/app/api/auth/send-magic-link/route";
import { sendEmail } from "@/lib/email";
import { _deliveriesDone } from "@/lib/sign-in-link/delivery";
import { _forgetCounts } from "@/lib/sign-in-link/rate-limit";
import { smtpSettings } from "@/lib/smtp-settings";

const USER = "mailer@example.com";
const ADDRESS = "https://vexa.example.com";
const PASS = "a-password-only-this-test-uses";
const ENCODED = [PASS, Buffer.from(PASS).toString("base64"), Buffer.from(`\0${USER}\0${PASS}`).toString("base64")];

let dir: string;
let key: string;
let cert: string;

beforeAll(() => {
  dir = mkdtempSync(path.join(tmpdir(), "smtp-test-"));
  execFileSync("openssl", [
    "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost",
    "-addext", "subjectAltName=DNS:localhost",
    "-keyout", path.join(dir, "key.pem"), "-out", path.join(dir, "cert.pem"),
  ], { stdio: "pipe" });
  key = readFileSync(path.join(dir, "key.pem"), "utf8");
  cert = readFileSync(path.join(dir, "cert.pem"), "utf8");
});
afterAll(() => rmSync(dir, { recursive: true, force: true }));

/** What a relay saw: every line, and whether the connection was encrypted when it came. */
interface Relay {
  port: number;
  connections: number;
  lines: { text: string; encrypted: boolean }[];
}
const servers: net.Server[] = [];

/** A small SMTP server that speaks over a real socket. */
async function relay(options: { startTls?: boolean; implicitTls?: boolean; login?: boolean } = {}): Promise<Relay> {
  const seen: Relay = { port: 0, connections: 0, lines: [] };

  function serve(socket: net.Socket, encrypted: boolean) {
    const say = (line: string) => socket.write(`${line}\r\n`);
    let buffer = "";
    let inMessage = false;
    let signedIn = !options.login;
    socket.on("error", () => {});
    socket.on("data", function onData(chunk: Buffer) {
      buffer += chunk.toString("utf8");
      for (let end = buffer.indexOf("\r\n"); end >= 0; end = buffer.indexOf("\r\n")) {
        const line = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        seen.lines.push({ text: line, encrypted });
        if (inMessage) {
          if (line === ".") {
            inMessage = false;
            say("250 queued");
          }
          continue;
        }
        const verb = line.toUpperCase();
        if (verb.startsWith("EHLO")) {
          if (options.startTls && !encrypted) say("250-STARTTLS");
          if (options.login) say("250-AUTH PLAIN");
          say("250 relay.example.com");
        } else if (verb === "STARTTLS" && options.startTls && !encrypted) {
          say("220 go ahead");
          socket.off("data", onData);
          serve(new tls.TLSSocket(socket, { isServer: true, key, cert }), true);
          return;
        } else if (verb.startsWith("AUTH PLAIN")) {
          signedIn = line.slice(11) === ENCODED[2];
          say(signedIn ? "235 signed in" : "535 wrong login");
        } else if (verb.startsWith("MAIL FROM") || verb.startsWith("RCPT TO")) {
          say(signedIn ? "250 ok" : "530 sign in first");
        } else if (verb === "DATA") {
          inMessage = true;
          say("354 go on");
        } else if (verb === "QUIT") {
          say("221 bye");
          socket.end();
        } else {
          say("502 not known here");
        }
      }
    });
  }

  const greet = (encrypted: boolean) => (socket: net.Socket) => {
    seen.connections += 1;
    serve(socket, encrypted);
    socket.write("220 relay.example.com\r\n");
  };
  const server = options.implicitTls
    ? tls.createServer({ key, cert }, greet(true)).on("tlsClientError", () => {})
    : net.createServer(greet(false));
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "localhost", resolve));
  seen.port = (server.address() as net.AddressInfo).port;
  return seen;
}

/** Makes this process trust the server's certificate, as NODE_EXTRA_CA_CERTS does from the start of one. */
function trustRelay() {
  const connect = tls.connect;
  vi.spyOn(tls, "connect").mockImplementation(((options: tls.ConnectionOptions, ...rest: []) =>
    connect({ ...options, ca: cert }, ...rest)) as typeof tls.connect);
}

function setUp(settings: Record<string, string>) {
  for (const [name, value] of Object.entries(settings)) vi.stubEnv(name, value);
}
const mail = { to: "member@example.com", subject: "Hello", html: "<p>Hello</p>" };
const texts = (seen: Relay) => seen.lines.map((line) => line.text);

function expectNoPassword(seen: Relay) {
  const all = texts(seen).join("\n");
  expect(all).not.toMatch(/^AUTH/im);
  for (const form of ENCODED) expect(all).not.toContain(form);
}

beforeEach(() => {
  for (const name of ["HOST", "PORT", "SECURE", "USER", "PASS", "FROM"]) vi.stubEnv(`SMTP_${name}`, "");
  for (const name of ["GOOGLE_CLIENT_ID", "AZURE_AD_CLIENT_ID", "VEXA_ALLOW_DIRECT_LOGIN"]) vi.stubEnv(name, "");
  vi.stubEnv("NEXT_PUBLIC_APP_URL", "");
  vi.stubEnv("NEXTAUTH_URL", ADDRESS);
  vi.stubEnv("VEXA_ADMIN_API_URL", "http://admin.test");
  vi.stubEnv("VEXA_API_URL", "http://gateway.test");
  vi.stubEnv("VEXA_ADMIN_API_KEY", "an-admin-key");
  vi.stubEnv("JWT_SECRET", "a-secret-only-these-tests-use-0123456789");
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ id: "1", email: mail.to }))));
});
afterEach(async () => {
  _forgetCounts();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  await Promise.all(servers.splice(0).map((server) => new Promise((done) => server.close(done))));
});

/** Ask for a link, and wait for the mail, which goes out after the answer. */
async function askForLink(headers: Record<string, string> = {}) {
  const answer = await sendLink(new NextRequest("http://dashboard.test/api/auth/send-magic-link", {
    method: "POST", body: JSON.stringify({ email: mail.to }), headers: { "sec-fetch-site": "same-origin", ...headers },
  }));
  await _deliveriesDone();
  return answer;
}

describe("a relay without a login", () => {
  it("takes the sign-in link with a host and a sender alone", async () => {
    const seen = await relay();
    setUp({ SMTP_HOST: "localhost", SMTP_PORT: String(seen.port), SMTP_FROM: "Our Vexa <vexa@example.com>" });

    const answer = await askForLink();

    expect(answer.status).toBe(200);
    expect((await answer.json()).mode).toBe("magic-link");
    expect(texts(seen)).toContain("MAIL FROM:<vexa@example.com>");
    expect(texts(seen)).toContain("RCPT TO:<member@example.com>");
    expect(texts(seen)).toContain("From: Our Vexa <vexa@example.com>");
    expectNoPassword(seen);
    const report = await (await health()).json();
    expect(report.authMode).toBe("magic-link");
    expect(report.checks.smtp).toEqual({ configured: true, optional: true });
  });

  it("is spoken to over STARTTLS when it offers it", async () => {
    trustRelay();
    const seen = await relay({ startTls: true });
    setUp({ SMTP_HOST: "localhost", SMTP_PORT: String(seen.port), SMTP_FROM: "vexa@example.com" });

    await sendEmail(mail);

    expect(seen.lines).toContainEqual({ text: "MAIL FROM:<vexa@example.com>", encrypted: true });
  });
});

describe("a relay with a login", () => {
  const login = { SMTP_HOST: "localhost", SMTP_USER: USER, SMTP_PASS: PASS };

  it("gets the login and the mail over STARTTLS, from the user when no sender is set", async () => {
    trustRelay();
    const seen = await relay({ startTls: true, login: true });
    setUp({ ...login, SMTP_PORT: String(seen.port) });

    await sendEmail(mail);

    expect(seen.lines).toContainEqual({ text: `AUTH PLAIN ${ENCODED[2]}`, encrypted: true });
    expect(seen.lines).toContainEqual({ text: `MAIL FROM:<${USER}>`, encrypted: true });
    expectNoPassword({ ...seen, lines: seen.lines.filter((line) => !line.encrypted) });
  });

  it("gets them over TLS from the first byte with SMTP_SECURE", async () => {
    trustRelay();
    const seen = await relay({ implicitTls: true, login: true });
    setUp({ ...login, SMTP_PORT: String(seen.port), SMTP_SECURE: "1" });

    await sendEmail(mail);

    expect(texts(seen)).toContain(`MAIL FROM:<${USER}>`);
  });

  it("is refused when it offers no TLS, and sees nothing of the password", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const seen = await relay({ login: true });
    setUp({ ...login, SMTP_PORT: String(seen.port) });

    expect((await askForLink()).status).toBe(200);
    expect(log.mock.calls.flat().join(" ")).toContain("Sign-in link not sent");

    expect(seen.connections).toBe(1);
    expectNoPassword(seen);
    expect(texts(seen).join("\n")).not.toContain("MAIL FROM");
  });

  it("is refused when its certificate is not trusted, and sees nothing of the password", async () => {
    const seen = await relay({ startTls: true, login: true });
    setUp({ ...login, SMTP_PORT: String(seen.port) });

    await expect(sendEmail(mail)).rejects.toThrow(/certificate/i);

    expect(seen.connections).toBe(1);
    expectNoPassword(seen);
  });
});

describe("a relay whose certificate comes from an authority of its own", () => {
  /** Send a mail from a process of its own, which reads NODE_EXTRA_CA_CERTS when it starts. */
  async function sendFromNewProcess(seen: Relay, env: Record<string, string>) {
    await build({
      configFile: false, logLevel: "silent", root: path.join(__dirname, ".."),
      resolve: { alias: { "@": path.join(__dirname, "../src") } }, ssr: { noExternal: true },
      build: { ssr: "src/lib/email.ts", outDir: dir, emptyOutDir: false, rollupOptions: { output: { entryFileNames: "email.mjs" } } },
    });
    const script = `const { sendEmail } = await import(${JSON.stringify(path.join(dir, "email.mjs"))});
      await sendEmail(${JSON.stringify(mail)});`;
    return new Promise<{ failed: boolean; said: string }>((resolve) =>
      execFile(process.execPath, ["--input-type=module", "-e", script], {
        env: {
          PATH: process.env.PATH, NODE_ENV: "production", NEXTAUTH_URL: ADDRESS,
          SMTP_HOST: "localhost", SMTP_PORT: String(seen.port), SMTP_USER: USER, SMTP_PASS: PASS, ...env,
        },
      }, (error, _out, said) => resolve({ failed: !!error, said })));
  }

  it("is trusted when NODE_EXTRA_CA_CERTS names it, and not without", async () => {
    const seen = await relay({ startTls: true, login: true });

    const refused = await sendFromNewProcess(seen, { NODE_EXTRA_CA_CERTS: "" });
    expect(refused.failed).toBe(true);
    expect(refused.said).toMatch(/certificate/i);
    expectNoPassword(seen);

    const sent = await sendFromNewProcess(seen, { NODE_EXTRA_CA_CERTS: path.join(dir, "cert.pem") });
    expect(sent).toEqual({ failed: false, said: "" });
    expect(seen.lines).toContainEqual({ text: `MAIL FROM:<${USER}>`, encrypted: true });
  }, 60_000);
});

describe("a missing setting", () => {
  it.each([
    ["SMTP_PASS", { SMTP_USER: USER, SMTP_FROM: "vexa@example.com" }],
    ["SMTP_USER", { SMTP_PASS: PASS, SMTP_FROM: "vexa@example.com" }],
    ["SMTP_FROM", {}],
    ["NEXTAUTH_URL", { SMTP_FROM: "vexa@example.com", NEXTAUTH_URL: "" }],
  ])("%s is named in health and in the log, and no mail goes out", async (missing, settings) => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const seen = await relay();
    setUp({ SMTP_HOST: "localhost", SMTP_PORT: String(seen.port), ...settings });

    const answer = await askForLink();
    expect(answer.status).toBe(503);
    expect((await answer.json()).code).toBe("AUTH_PROVIDER_NOT_CONFIGURED");
    const logged = log.mock.calls.flat().join(" ");
    expect(logged).toContain(`${missing} is not set`);
    expect(logged).not.toContain(PASS);

    const report = await (await health()).json();
    expect(report.status).toBe("degraded");
    expect(report.checks.smtp.configured).toBe(false);
    expect(report.checks.smtp.error).toContain(`${missing} is not set`);
    expect(report.missingConfig).toEqual([missing]);

    await expect(sendEmail(mail)).rejects.toThrow(`${missing} is not set`);
    expect(seen.connections).toBe(0);
  });

  it("is no fault when no relay is named", async () => {
    setUp({ SMTP_USER: USER });
    expect(smtpSettings()).toEqual({ state: "off" });
    const report = await (await health()).json();
    expect(report.checks.smtp.error).toBe("SMTP not configured; direct login disabled");
    expect(report.missingConfig).toEqual([]);
  });
});

describe("the address in the link", () => {
  const OTHER = { origin: "https://other.example.net", host: "other.example.net", "x-forwarded-host": "other.example.net" };
  const relaySettings = (seen: Relay) => setUp({ SMTP_HOST: "localhost", SMTP_PORT: String(seen.port), SMTP_FROM: "vexa@example.com" });

  it.each([
    ["NEXTAUTH_URL", { NEXTAUTH_URL: `${ADDRESS}/` }],
    ["NEXT_PUBLIC_APP_URL", { NEXTAUTH_URL: "", NEXT_PUBLIC_APP_URL: ADDRESS }],
  ])("is the configured one, from %s", async (_name, settings) => {
    const seen = await relay();
    relaySettings(seen);
    setUp(settings);

    expect((await askForLink(OTHER)).status).toBe(200);

    // A long line of the message is cut with "=" at its end.
    const message = texts(seen).join("\n").replace(/=\n/g, "");
    expect(message).toContain(`${ADDRESS}/auth/verify?token=`);
    expect(message).not.toContain("other.example.net");
  });

  it.each(["dashboard.example.com", "ftp://vexa.example.com", "https://user:word@vexa.example.com"])(
    "is a web address, not %s",
    (address) => {
      setUp({ SMTP_HOST: "relay.example.com", SMTP_FROM: "vexa@example.com", NEXTAUTH_URL: address });
      const settings = smtpSettings();
      expect(settings).toMatchObject({ state: "faulty", setting: "NEXTAUTH_URL" });
      expect(JSON.stringify(settings)).toContain("is not a web address");
      expect(JSON.stringify(settings)).not.toContain(address);
    },
  );

  it("is required: without one no mail goes out", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const seen = await relay();
    relaySettings(seen);
    setUp({ NEXTAUTH_URL: "" });

    expect((await askForLink(OTHER)).status).toBe(503);

    expect(seen.connections).toBe(0);
    expect(log.mock.calls.flat().join(" ")).toContain("NEXTAUTH_URL is not set (Lite: DASHBOARD_PUBLIC_URL, Helm: dashboard.publicUrl)");
  });
});

describe("the port", () => {
  it.each([
    ["25 without a login", { SMTP_FROM: "vexa@example.com" }, 25],
    ["587 with a login", { SMTP_USER: USER, SMTP_PASS: PASS }, 587],
    ["the one that is set", { SMTP_USER: USER, SMTP_PASS: PASS, SMTP_PORT: "2525" }, 2525],
  ])("is %s", (_name, settings, port) => {
    setUp({ SMTP_HOST: "relay.example.com", ...settings });
    expect(smtpSettings()).toMatchObject({ state: "on", port });
  });
});
