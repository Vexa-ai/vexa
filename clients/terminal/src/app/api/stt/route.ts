/** POST /api/stt[?prompt=…] — speech-to-text proxy for composer dictation.
 *
 *  Body: audio/flac (default from ui-kit/micDictation) or audio/wav, 16 kHz mono. `language` (optional)
 *  is passed on as the STT's language; absent, the STT detects it. No record is created. Forwards to the same
 *  transcription service the meeting pipeline uses (`TRANSCRIPTION_SERVICE_URL`,
 *  OpenAI-compatible /v1/audio/transcriptions — see @vexa/transcribe-whisper's
 *  TranscriptionClient for the canonical contract). `prompt` carries the already-
 *  confirmed text for context continuity (streaming re-submission, exactly like the
 *  meeting pipeline). Returns `{ text, words }` — word timestamps drive the client's
 *  LocalAgreement confirm/trim. The bearer token stays server-side.
 */
import { randomUUID } from "node:crypto";
import { NextResponse } from "next/server";
import { resolveApiKey } from "../proxyAuth";
import { sttEndpoint } from "./endpoint";

export const runtime = "nodejs";

const MAX_BYTES = 25 * 1024 * 1024; // ~13 min of 16 kHz WAV — far beyond any dictation window

interface UpstreamWord { word?: string; start?: number; end?: number }
interface UpstreamSegment { text?: string; words?: UpstreamWord[] }

export async function POST(req: Request): Promise<NextResponse> {
  // Auth gate: this forwards to the shared transcription service with a server-side
  // bearer token. Without a check it's an open, credentialed Whisper proxy (cost/abuse
  // vector) — require the same per-user key every other proxy route resolves.
  if (!(await resolveApiKey())) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });

  const base = (process.env.TRANSCRIPTION_SERVICE_URL ?? "").replace(/\/+$/, "");
  if (!base) return NextResponse.json({ error: "Transcription is not configured (TRANSCRIPTION_SERVICE_URL)" }, { status: 503 });
  const endpoint = sttEndpoint(base);

  const wav = await req.arrayBuffer();
  if (wav.byteLength < 100) return NextResponse.json({ error: "Empty recording" }, { status: 400 });
  if (wav.byteLength > MAX_BYTES) return NextResponse.json({ error: "Recording too long" }, { status: 413 });

  const params = new URL(req.url).searchParams;
  const prompt = params.get("prompt") ?? "";
  const language = (params.get("language") ?? "").trim();
  const flac = (req.headers.get("content-type") ?? "").includes("flac");

  const form = new FormData();
  form.append("file", new Blob([wav], { type: flac ? "audio/flac" : "audio/wav" }), flac ? "dictation.flac" : "dictation.wav");
  // The deployment's STT model id (validating backends reject unknown ids) — same env the
  // meeting pipeline's invocation carries; unset → whisper-1.
  form.append("model", process.env.TRANSCRIPTION_MODEL || "whisper-1");
  form.append("response_format", "verbose_json");
  form.append("timestamp_granularities", "word");
  if (prompt) form.append("prompt", prompt.slice(0, 800));
  if (/^[a-z]{2,3}$/.test(language)) form.append("language", language);

  // One clip is one request, never retried here, so each forward carries its own Idempotency-Key
  // (the hosted transcription API requires one).
  const headers: Record<string, string> = { "Idempotency-Key": randomUUID() };
  const token = process.env.TRANSCRIPTION_SERVICE_TOKEN;
  if (token) headers.Authorization = `Bearer ${token}`;

  try {
    const r = await fetch(endpoint, { method: "POST", headers, body: form, signal: AbortSignal.timeout(30000) });
    if (!r.ok) {
      const detail = await r.text().catch(() => "");
      return NextResponse.json({ error: `Transcription failed (${r.status})`, detail: detail.slice(0, 300) }, { status: 502 });
    }
    const data = (await r.json()) as { text?: string; segments?: UpstreamSegment[] };
    const words = (data.segments ?? []).flatMap((s) => s.words ?? [])
      .filter((w) => typeof w.word === "string")
      .map((w) => ({ word: w.word as string, start: w.start ?? 0, end: w.end ?? 0 }));
    return NextResponse.json({ text: (data.text ?? "").trim(), words });
  } catch (err) {
    const timeout = err instanceof Error && err.name === "TimeoutError";
    return NextResponse.json({ error: timeout ? "Transcription timed out" : "Transcription unreachable" }, { status: 502 });
  }
}
