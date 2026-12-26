#!/usr/bin/env node
// read-redis-transcript — turn a `redis-cli XRANGE transcription_segments <min> +` dump (on stdin)
// into the `{ segments:[…] }` shape `analyze.mjs` scores (via TRANSCRIPT_FILE). This is the read
// half of the standalone-bot harness: the bot writes its transcript to that stream (see
// meetings/bot/src/adapters/transcript-redis.ts), so there is no gateway meeting-record to fetch.
//
// Each entry's `payload` is `{"type":"transcription","meeting_id":…,"segments":[segment]}`, or
// `{"type":"transcript_retract","segment_ids":[…]}` for drafts the bot withdrew. A segment is published
// again as it changes (a draft, then its final): the last version of each `segment_id` stands, a
// withdrawn id is dropped, and only finished segments (`completed` not false) are kept. The stream
// holds every meeting's entries: only those of the meeting id given are read.
//
//   ssh <bot-host> "docker exec vexa-redis-1 redis-cli XRANGE transcription_segments $SINCE +" \
//     | node src/read-redis-transcript.mjs <meeting_id> > transcript.json
//   TRANSCRIPT_FILE=transcript.json node src/analyze.mjs google_meet <native_id>
//
// In piped (non-tty) mode redis-cli prints each array element on its own line, so each payload
// JSON lands on a line of its own; we scan every line for a parseable payload. Robust to the
// id/field-name lines around it (they don't parse as one).

const MEETING = process.argv[2];
if (!MEETING) { console.error('usage: read-redis-transcript.mjs <meeting_id>  (the XRANGE dump on stdin)'); process.exit(1); }

let raw = '';
process.stdin.setEncoding('utf8');
for await (const chunk of process.stdin) raw += chunk;

const byId = new Map();
for (let line of raw.split('\n')) {
  line = line.trim();
  // redis-cli may wrap the value in quotes and backslash-escape it; unwrap a single outer layer.
  if (line.startsWith('"') && line.endsWith('"')) {
    try { line = JSON.parse(line); } catch { /* not a quoted string — use as-is */ }
  }
  if (typeof line !== 'string' || line[0] !== '{') continue;
  let o;
  try { o = JSON.parse(line); } catch { continue; }
  if (String(o?.meeting_id) !== MEETING) continue;
  if (o?.type === 'transcript_retract') {
    for (const id of o.segment_ids ?? []) byId.delete(id);
    continue;
  }
  if (o?.type !== 'transcription') continue;
  for (const seg of o.segments ?? [o]) {
    if (typeof seg?.text !== 'string') continue;
    byId.set(seg.segment_id ?? `${seg.start}|${seg.end}|${seg.text}`, seg);
  }
}

// Keep the fields analyze.mjs reads; drop the discriminator a top-level segment carries.
const segments = [...byId.values()].filter((s) => s.completed !== false).map(({ type, ...seg }) => (void type, seg));
segments.sort((a, b) => (a.start || 0) - (b.start || 0));
process.stdout.write(JSON.stringify({ segments }) + '\n');
process.stderr.write(`[read-redis-transcript] ${segments.length} transcript.v1 segment(s)\n`);
