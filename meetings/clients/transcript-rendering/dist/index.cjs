"use strict";
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

// src/index.ts
var index_exports = {};
__export(index_exports, {
  addSegment: () => addSegment,
  applyTranscriptTick: () => applyTranscriptTick,
  bootstrapConfirmed: () => bootstrapConfirmed,
  bootstrapSegments: () => bootstrapSegments,
  createTranscriptManager: () => createTranscriptManager,
  createTranscriptState: () => createTranscriptState,
  deduplicateByIdentity: () => deduplicateByIdentity,
  deduplicateSegments: () => deduplicateSegments,
  groupSegments: () => groupSegments,
  parseUTCTimestamp: () => parseUTCTimestamp,
  recomputeTranscripts: () => recomputeTranscripts,
  retractSegments: () => retractSegments,
  sortByStartTime: () => sortByStartTime,
  sortSegments: () => sortSegments,
  upsertSegments: () => upsertSegments
});
module.exports = __toCommonJS(index_exports);

// src/timestamps.ts
function parseUTCTimestamp(timestamp) {
  const hasZone = /[zZ]$/.test(timestamp) || /[+-]\d{2}:?\d{2}$/.test(timestamp);
  if (!hasZone) return /* @__PURE__ */ new Date(`${timestamp}Z`);
  return new Date(timestamp.replace(/([+-]\d{2})(\d{2})$/, "$1:$2"));
}
var instants = /* @__PURE__ */ new Map();
var INSTANTS_MAX = 1e5;
function instantOf(timestamp) {
  let at = instants.get(timestamp);
  if (at === void 0) {
    if (instants.size >= INSTANTS_MAX) instants.clear();
    at = parseUTCTimestamp(timestamp).getTime();
    instants.set(timestamp, at);
  }
  return at;
}
function compareTimestamps(a, b) {
  const ta = instantOf(a);
  const tb = instantOf(b);
  const na = Number.isNaN(ta), nb = Number.isNaN(tb);
  if (na !== nb) return na ? 1 : -1;
  if (!na && ta !== tb) return ta - tb;
  return a.localeCompare(b);
}

// src/dedup.ts
function endTimeOf(seg) {
  return seg.absolute_end_time || seg.absolute_start_time;
}
function normalizeText(t) {
  let s = (t || "").trim().toLowerCase();
  let end = s.length;
  while (end > 0 && ".,!?;:".includes(s[end - 1])) end--;
  return s.slice(0, end).replace(/\s+/g, " ");
}
function deduplicateSegments(segments) {
  if (segments.length === 0) return segments;
  const deduped = [];
  for (const seg of segments) {
    if (deduped.length === 0) {
      deduped.push(seg);
      continue;
    }
    const last = deduped[deduped.length - 1];
    if ((seg.speaker || "") !== (last.speaker || "")) {
      deduped.push(seg);
      continue;
    }
    const segStart = parseUTCTimestamp(seg.absolute_start_time).getTime();
    const segEnd = parseUTCTimestamp(endTimeOf(seg)).getTime();
    const lastStart = parseUTCTimestamp(last.absolute_start_time).getTime();
    const lastEnd = parseUTCTimestamp(endTimeOf(last)).getTime();
    const segStartSec = segStart / 1e3;
    const segEndSec = segEnd / 1e3;
    const lastStartSec = lastStart / 1e3;
    const lastEndSec = lastEnd / 1e3;
    const sameText = (seg.text || "").trim() === (last.text || "").trim();
    const segOpen = !seg.absolute_end_time;
    const lastOpen = !last.absolute_end_time;
    const overlaps = Math.max(segStartSec, lastStartSec) < Math.min(segEndSec, lastEndSec) || segOpen && segStartSec >= lastStartSec && segStartSec <= lastEndSec || lastOpen && lastStartSec >= segStartSec && lastStartSec <= segEndSec;
    const gapSec = (segStart - lastEnd) / 1e3;
    if (!overlaps && sameText && gapSec >= 0 && gapSec <= 1) {
      if (preferSeg(seg, last)) {
        deduped[deduped.length - 1] = seg;
      }
      continue;
    }
    if (overlaps) {
      const segFullyInsideLast = segStartSec >= lastStartSec && segEndSec <= lastEndSec;
      const lastFullyInsideSeg = lastStartSec >= segStartSec && lastEndSec <= segEndSec;
      if (sameText) {
        if (preferSeg(seg, last)) {
          deduped[deduped.length - 1] = seg;
        }
        continue;
      }
      if (segFullyInsideLast) {
        if (seg.completed && !last.completed) {
          deduped[deduped.length - 1] = seg;
        }
        continue;
      }
      if (lastFullyInsideSeg) {
        if (last.completed && !seg.completed) {
          continue;
        }
        deduped[deduped.length - 1] = seg;
        continue;
      }
      const segTextClean = normalizeText(seg.text || "");
      const lastTextClean = normalizeText(last.text || "");
      const segDuration = segEndSec - segStartSec;
      const lastDuration = lastEndSec - lastStartSec;
      const overlapStart = Math.max(segStartSec, lastStartSec);
      const overlapEnd = Math.min(segEndSec, lastEndSec);
      const overlapDuration = overlapEnd - overlapStart;
      const overlapRatioSeg = segDuration > 0 ? overlapDuration / segDuration : 0;
      const overlapRatioLast = lastDuration > 0 ? overlapDuration / lastDuration : 0;
      const segExpandsLast = Boolean(lastTextClean) && Boolean(segTextClean) && segTextClean.includes(lastTextClean) && segTextClean.length > lastTextClean.length;
      if (segExpandsLast && overlapRatioLast >= 0.5 && (seg.completed || !last.completed)) {
        deduped[deduped.length - 1] = seg;
        continue;
      }
      const segIsTailRepeat = Boolean(segTextClean) && Boolean(lastTextClean) && lastTextClean.includes(segTextClean);
      if (segIsTailRepeat) {
        const segWordCount = segTextClean.split(/\s+/).filter((w) => w.length > 0).length;
        if (segDuration <= 1.5 && segWordCount <= 2 && overlapRatioSeg >= 0.25) {
          continue;
        }
      }
    }
    deduped.push(seg);
  }
  return deduped;
}
function preferSeg(seg, last) {
  if (seg.completed && !last.completed) return true;
  if (!seg.completed && last.completed) return false;
  const segDur = parseUTCTimestamp(endTimeOf(seg)).getTime() - parseUTCTimestamp(seg.absolute_start_time).getTime();
  const lastDur = parseUTCTimestamp(endTimeOf(last)).getTime() - parseUTCTimestamp(last.absolute_start_time).getTime();
  return segDur > lastDur;
}
function upsertSegments(existing, incoming) {
  for (const seg of incoming) {
    if (!seg.absolute_start_time || !(seg.text || "").trim()) continue;
    const key = seg.segment_id || seg.absolute_start_time;
    const prev = existing.get(key);
    if (seg.completed && seg.speaker) {
      for (const [k, v] of existing.entries()) {
        if (k === key) continue;
        if (!v.completed && v.speaker === seg.speaker && k.includes(":draft:")) {
          existing.delete(k);
        }
      }
    }
    if (prev) {
      const prevText = (prev.text || "").trim();
      const newText = (seg.text || "").trim();
      const completedChanged = Boolean(prev.completed) !== Boolean(seg.completed);
      if (prevText !== newText || completedChanged) {
        existing.set(key, seg);
        continue;
      }
      if (prev.updated_at && seg.updated_at && prev.updated_at >= seg.updated_at) {
        continue;
      }
    }
    existing.set(key, seg);
  }
  const textIndex = /* @__PURE__ */ new Map();
  for (const [key, seg] of existing.entries()) {
    const textKey = `${seg.speaker || ""}:${(seg.text || "").trim()}`;
    const existingKey = textIndex.get(textKey);
    if (existingKey && existingKey !== key) {
      const prev = existing.get(existingKey);
      if (prev) {
        if (seg.completed && !prev.completed) {
          existing.delete(existingKey);
        } else if (!seg.completed && prev.completed) {
          existing.delete(key);
          continue;
        }
      }
    }
    textIndex.set(textKey, key);
  }
  return existing;
}
function sortSegments(segments) {
  return [...segments].sort(
    (a, b) => compareTimestamps(a.absolute_start_time, b.absolute_start_time)
  );
}
function sortByStartTime(segments) {
  return [...segments].sort((a, b) => {
    const aStart = a.start_time ?? 0;
    const bStart = b.start_time ?? 0;
    if (aStart !== bStart) return aStart - bStart;
    return compareTimestamps(a.absolute_start_time, b.absolute_start_time);
  });
}
function deduplicateByIdentity(segments) {
  const seen = /* @__PURE__ */ new Map();
  for (const seg of segments) {
    const key = seg.segment_id || seg.absolute_start_time;
    const existing = seen.get(key);
    if (!existing || seg.updated_at && existing.updated_at && seg.updated_at > existing.updated_at) {
      seen.set(key, seg);
    }
  }
  return Array.from(seen.values());
}

// src/grouping.ts
var DEFAULT_MAX_CHARS = 512;
function defaultGetGroupKey(segment) {
  return segment.speaker || "Unknown";
}
function groupSegments(segments, options = {}) {
  if (!segments || segments.length === 0) return [];
  const getGroupKey = options.getGroupKey ?? defaultGetGroupKey;
  const maxChars = options.maxCharsPerGroup ?? DEFAULT_MAX_CHARS;
  const sorted = [...segments].sort(
    (a, b) => compareTimestamps(a.absolute_start_time, b.absolute_start_time)
  );
  const rawGroups = [];
  let current = null;
  for (const seg of sorted) {
    const text = (seg.text || "").trim();
    if (!text) continue;
    const key = getGroupKey(seg);
    if (current && current.key === key) {
      current.segments.push(seg);
    } else {
      if (current) rawGroups.push(current);
      current = { key, segments: [seg] };
    }
  }
  if (current) rawGroups.push(current);
  const groups = [];
  for (const raw of rawGroups) {
    if (raw.segments.length === 0) continue;
    let chunkSegments = [];
    let chunkText = "";
    const flushChunk = () => {
      if (chunkSegments.length === 0) return;
      const first = chunkSegments[0];
      const last = chunkSegments[chunkSegments.length - 1];
      groups.push({
        key: raw.key,
        startTime: first.absolute_start_time,
        endTime: last.absolute_end_time || last.absolute_start_time,
        startTimeSeconds: first.start_time ?? 0,
        endTimeSeconds: last.end_time ?? 0,
        combinedText: chunkText.trim(),
        segments: chunkSegments
      });
      chunkSegments = [];
      chunkText = "";
    };
    for (const seg of raw.segments) {
      const segText = (seg.text || "").trim();
      if (!segText) continue;
      const candidate = chunkText ? `${chunkText} ${segText}` : segText;
      if (chunkSegments.length > 0 && candidate.length > maxChars) {
        flushChunk();
      }
      chunkSegments.push(seg);
      chunkText = chunkText ? `${chunkText} ${segText}` : segText;
    }
    flushChunk();
  }
  return groups;
}

// src/state.ts
function createTranscriptState() {
  return { confirmed: /* @__PURE__ */ new Map(), pendingBySpeaker: /* @__PURE__ */ new Map() };
}
function segKey(seg) {
  return seg.segment_id || seg.absolute_start_time;
}
function bootstrapConfirmed(state, segments) {
  state.confirmed.clear();
  state.pendingBySpeaker.clear();
  for (const seg of segments) {
    if (!seg.absolute_start_time || !(seg.text || "").trim()) continue;
    state.confirmed.set(segKey(seg), seg);
  }
  return recomputeTranscripts(state);
}
function applyTranscriptTick(state, confirmed, pending, speaker) {
  let changed = false;
  for (const seg of confirmed) {
    if (!seg.absolute_start_time || !(seg.text || "").trim()) continue;
    state.confirmed.set(segKey(seg), seg);
    changed = true;
  }
  if (speaker !== void 0 && speaker !== null) {
    const validPending = (pending || []).filter(
      (s) => s.absolute_start_time && (s.text || "").trim()
    );
    if (validPending.length > 0) {
      state.pendingBySpeaker.set(speaker, validPending);
    } else {
      state.pendingBySpeaker.delete(speaker);
    }
    changed = true;
  }
  if (!changed) return null;
  return recomputeTranscripts(state);
}
function retractSegments(state, segmentIds) {
  if (!segmentIds || segmentIds.length === 0) return null;
  const ids = new Set(segmentIds);
  let changed = false;
  for (const [key, seg] of state.confirmed) {
    if (!ids.has(key) && !ids.has(segKey(seg))) continue;
    state.confirmed.delete(key);
    changed = true;
  }
  for (const [speaker, segs] of state.pendingBySpeaker) {
    const kept = segs.filter((s) => !ids.has(segKey(s)));
    if (kept.length === segs.length) continue;
    if (kept.length > 0) state.pendingBySpeaker.set(speaker, kept);
    else state.pendingBySpeaker.delete(speaker);
    changed = true;
  }
  if (!changed) return null;
  return recomputeTranscripts(state);
}
function timeSpan(seg) {
  const start = instantOf(seg.absolute_start_time);
  const end = seg.absolute_end_time ? instantOf(seg.absolute_end_time) : NaN;
  return { start, end: Number.isNaN(end) ? start : end };
}
var OVERLAP_SLACK_MS = 1e3;
function spansOverlap(a, b) {
  if (Number.isNaN(a.start) || Number.isNaN(b.start)) return true;
  return a.start <= b.end + OVERLAP_SLACK_MS && b.start <= a.end + OVERLAP_SLACK_MS;
}
function recomputeTranscripts(state) {
  const confirmedBySpeaker = /* @__PURE__ */ new Map();
  for (const seg of state.confirmed.values()) {
    const speaker = seg.speaker || "";
    if (!confirmedBySpeaker.has(speaker)) confirmedBySpeaker.set(speaker, []);
    confirmedBySpeaker.get(speaker).push({ text: (seg.text || "").trim(), span: timeSpan(seg) });
  }
  const all = [...state.confirmed.values()];
  for (const [speaker, segs] of state.pendingBySpeaker) {
    const confirmed = confirmedBySpeaker.get(speaker);
    for (const seg of segs) {
      const pt = (seg.text || "").trim();
      const span = timeSpan(seg);
      let isStale = false;
      if (confirmed) {
        for (const { text: ct, span: cspan } of confirmed) {
          if ((pt === ct || pt.startsWith(ct) || ct.startsWith(pt)) && spansOverlap(span, cspan)) {
            isStale = true;
            break;
          }
        }
      }
      if (isStale) continue;
      all.push(seg);
    }
  }
  all.sort((a, b) => compareTimestamps(a.absolute_start_time, b.absolute_start_time));
  return all;
}
function addSegment(segments, segment) {
  const key = segKey(segment);
  const existingIndex = segments.findIndex((t) => segKey(t) === key);
  let updated;
  if (existingIndex !== -1) {
    updated = [...segments];
    updated[existingIndex] = segment;
  } else {
    updated = [...segments, segment];
    if (segment.completed && segment.speaker) {
      const segStart = segment.start_time ?? 0;
      const segEnd = segment.end_time ?? segStart;
      updated = updated.filter((t) => {
        if (t === segment) return true;
        if (t.completed) return true;
        if (t.speaker !== segment.speaker) return true;
        const tStart = t.start_time ?? 0;
        const tEnd = t.end_time ?? tStart;
        const overlaps = tStart < segEnd && tEnd > segStart;
        return !overlaps;
      });
    }
  }
  return updated;
}
function bootstrapSegments(segments) {
  const valid = segments.filter(
    (seg) => seg.absolute_start_time && (seg.text || "").trim()
  );
  const map = /* @__PURE__ */ new Map();
  for (const seg of valid) {
    map.set(segKey(seg), seg);
  }
  return Array.from(map.values());
}

// src/manager.ts
function createTranscriptManager() {
  let state = createTranscriptState();
  function finalize(segments) {
    return sortByStartTime(deduplicateSegments(sortSegments(deduplicateByIdentity(segments))));
  }
  return {
    bootstrap(segments) {
      return finalize(bootstrapConfirmed(state, segments));
    },
    handleMessage(message) {
      if (message.type === "transcript_retract") {
        const result2 = retractSegments(state, message.segment_ids || []);
        return result2 ? finalize(result2) : null;
      }
      if (message.type !== "transcript") return null;
      const confirmed = message.confirmed || [];
      const pending = message.pending || [];
      const speaker = message.speaker ?? void 0;
      const result = applyTranscriptTick(state, confirmed, pending, speaker);
      return result ? finalize(result) : null;
    },
    getSegments() {
      return finalize(recomputeTranscripts(state));
    },
    getState() {
      return state;
    },
    clear() {
      state = createTranscriptState();
    }
  };
}
// Annotate the CommonJS export names for ESM import in node:
0 && (module.exports = {
  addSegment,
  applyTranscriptTick,
  bootstrapConfirmed,
  bootstrapSegments,
  createTranscriptManager,
  createTranscriptState,
  deduplicateByIdentity,
  deduplicateSegments,
  groupSegments,
  parseUTCTimestamp,
  recomputeTranscripts,
  retractSegments,
  sortByStartTime,
  sortSegments,
  upsertSegments
});
