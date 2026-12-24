/**
 * Chunks arrive in any order, per session; when the session ends, one master file comes out.
 *
 * A session ends on the chunk marked final or on close(key). Closing matters as much as the final
 * chunk: when a recording is stopped, the connection often closes before the last chunk is flushed,
 * and close() must then give the same master a clean final chunk would.
 *
 * No socket and no disk: the only effect is the onMaster callback the host hands in. Meeting API's
 * finalizer does the same job in Python; both are held to the vectors in contracts/golden/lifecycle/.
 */

import { buildRecordingMaster } from "./recording-codec";

/** The container of a master file, as the chunk's `format` names it. */
export type RecordingMasterFormat = "webm" | "wav";

/** A finished master, ready for the host to store and serve. */
export interface RecordingMaster {
  /** The session the chunks were collected under, e.g. `platform/native_meeting_id`. */
  key: string;
  format: RecordingMasterFormat;
  /** The assembled media file. */
  bytes: Buffer;
  /** How many non-empty chunks went into it. */
  chunks: number;
}

export interface RecordingAssemblerOptions {
  /** Called once per session, when the final chunk or close() assembles the master. */
  onMaster: (master: RecordingMaster) => void;
  /** Where log lines go; silent if absent. */
  log?: (msg: string) => void;
}

export interface RecordingAssembler {
  /**
   * Take one chunk for `key`. Order does not matter; chunks are sorted by seq at assembly. A chunk
   * marked final (it may be empty) assembles the master and clears the session, so the same key can
   * record again.
   */
  chunk(key: string, seq: number, isFinal: boolean, format: RecordingMasterFormat, bytes: Uint8Array): void;
  /** Assemble what the session has, even though no final chunk arrived. Does nothing if the session
   *  was already assembled or never had a chunk. */
  close(key: string): void;
}

/** What is kept per session until it ends. */
interface Session {
  format: RecordingMasterFormat;
  chunks: Map<number, Buffer>;
  /** The first WebM chunk seen that starts with the container header, kept so the master still has a
   *  header if chunk 0 is missing from the set that gets assembled. */
  initSegment?: Buffer;
}

/** The four bytes every WebM file starts with. */
const EBML_MAGIC = Buffer.from([0x1a, 0x45, 0xdf, 0xa3]);

const startsWithEbmlHeader = (bytes: Buffer): boolean => bytes.subarray(0, 4).equals(EBML_MAGIC);

export function createRecordingAssembler({ onMaster, log = () => { /* silent */ } }: RecordingAssemblerOptions): RecordingAssembler {
  const sessions = new Map<string, Session>();

  function finalize(key: string, reason: string): void {
    const session = sessions.get(key);
    if (!session) return;
    sessions.delete(key);
    const { format, initSegment } = session;
    const ordered = [...session.chunks].sort(([a], [b]) => a - b).map(([, bytes]) => bytes);
    if (ordered.length === 0) { log(`[recording] ${key} ${reason} with no media chunks — nothing to assemble`); return; }
    if (format === "webm" && initSegment && !startsWithEbmlHeader(ordered[0])) {
      log(`[recording] ${key} ${reason} — first chunk is headerless (cluster-only); prepending retained EBML init segment (${initSegment.length}B)`);
      ordered.unshift(initSegment);
    }
    try {
      const bytes = buildRecordingMaster(format, ordered);
      log(`[recording] ${key} master assembled (${reason}) — ${format}, ${ordered.length} chunk(s), ${bytes.length}B`);
      onMaster({ key, format, bytes, chunks: ordered.length });
    } catch (e: any) {
      log(`[recording] ${key} master assembly FAILED: ${e?.message || e}`);
    }
  }

  return {
    chunk(key, seq, isFinal, format, bytes) {
      let session = sessions.get(key);
      if (!session) sessions.set(key, session = { format, chunks: new Map() });
      if (bytes.length) {
        const chunk = Buffer.from(bytes);
        session.chunks.set(seq, chunk);
        if (session.format === "webm" && startsWithEbmlHeader(chunk)) session.initSegment ??= chunk;
      }
      if (isFinal) finalize(key, "is_final");
    },
    close: (key) => finalize(key, "session-close"),
  };
}
