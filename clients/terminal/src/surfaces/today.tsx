"use client";
/** Today — the Meetings surface's CENTER tab, v5 AGENDA TIMELINE (design-spec
 *  today-v5-agenda-timeline, owner-approved mockup). ONE time axis:
 *
 *    "Coming up"  — a day-grouped agenda card for the visible week (‹ › pages weeks). A live
 *                   meeting shows IN PLACE on its day row (green bar) — no separate NOW zone.
 *    past feed    — reverse-chron day-grouped rows below: faces · title · one state phrase.
 *
 *  RENDERING LAW (binding): a meeting row is ONE line — title + time (+ faces on past rows).
 *  The ONLY extra ink is ONE inline deviation phrase (`in meeting →` · `bot couldn't join` ·
 *  `no meeting link` · `no brief yet` · `recap ready`), each deep-linking to the right page. A prepared meeting is
 *  the quiet default and carries NO phrase. Depth lives on the per-state pages, not here.
 *  Supersedes the v4 zones (NOW/NEXT/THIS WEEK/LATER/TO REVIEW) — same intent, less vocabulary. */
import { useEffect, useState, useSyncExternalStore } from "react";
import { registerTab } from "../contributions";
import { Icon } from "../ui-kit";
import { useService } from "../platform";
import { LayoutServiceId } from "../platform/layout";
import { usePreviewPinTab } from "./previewPinTab";
import type { MeetingMock } from "./meetingModel";
import { useLiveMeetings, fetchDurableTranscript } from "./liveMeetings";
import { groupMeetings, type MeetingGroup } from "./meetingGroups";
import { meetingTab } from "./meeting";
import { MeetingsOnboarding } from "./meetingsOnboarding";
import { findBriefNote } from "./briefNote";
import { listWorkspaceTree } from "../data/workspaceApi";

// ── reviewed-recaps store (localStorage) — opening a recap retires its phrase ──────────────────
const REVIEWED_KEY = "vexa.reviewedMeetings";
let reviewed: Set<string> = new Set();
try { reviewed = new Set(JSON.parse(localStorage.getItem(REVIEWED_KEY) ?? "[]") as string[]); } catch { /* fresh */ }
const reviewedSubs = new Set<() => void>();
let reviewedSnapshot: string[] = [...reviewed];
export function markReviewed(runId: string): void {
  if (reviewed.has(runId)) return;
  reviewed.add(runId);
  reviewedSnapshot = [...reviewed];
  try { localStorage.setItem(REVIEWED_KEY, JSON.stringify(reviewedSnapshot.slice(-500))); } catch { /* quota */ }
  reviewedSubs.forEach((f) => f());
}
function useReviewed(): Set<string> {
  useSyncExternalStore(
    (cb) => { reviewedSubs.add(cb); return () => reviewedSubs.delete(cb); },
    () => reviewedSnapshot,
    () => reviewedSnapshot,
  );
  return reviewed;
}

// ── pure timeline splitters (unit-tested offline) ─────────────────────────────────────────────
export interface AgendaDay { key: string; date: Date; groups: MeetingGroup[] }

const dayKey = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const startOfDay = (d: Date) => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };

/** The agenda window: day-grouped upcoming (+live) meetings for the week starting at
 *  today + 7·weekOffset days. Unscheduled plans attach to TODAY (offset 0 only) — they need
 *  attention but have no place on a time axis. Days without events are omitted, except today. */
export function agendaWindow(groups: MeetingGroup[], now: Date = new Date(), weekOffset = 0): AgendaDay[] {
  const start = startOfDay(now);
  start.setDate(start.getDate() + weekOffset * 7);
  const end = new Date(start); end.setDate(end.getDate() + 7);
  const days = new Map<string, AgendaDay>();
  const put = (d: Date, g: MeetingGroup) => {
    const k = dayKey(d);
    let day = days.get(k);
    if (!day) { day = { key: k, date: startOfDay(d), groups: [] }; days.set(k, day); }
    day.groups.push(g);
  };
  for (const g of groups) {
    if (g.phase !== "prep" && g.phase !== "live") continue;
    const at = g.current.scheduled_at ? new Date(g.current.scheduled_at) : null;
    if (at && Number.isFinite(at.getTime())) {
      // a live meeting always shows — clamp a stale/past schedule onto today so it can't vanish
      const slot = g.phase === "live" && at < start ? new Date(now) : at;
      if (slot >= start && slot < end) put(slot, g);
    } else if (weekOffset === 0) {
      put(new Date(now), g);   // unscheduled (or undated live) → today's row, "no time set"
    }
  }
  // today's row always renders on the current week so "No events today" is stated honestly
  if (weekOffset === 0 && !days.has(dayKey(now))) days.set(dayKey(now), { key: dayKey(now), date: startOfDay(now), groups: [] });
  const out = [...days.values()].sort((a, b) => a.date.getTime() - b.date.getTime());
  for (const day of out) {
    day.groups.sort((a, b) => (a.current.scheduled_at ?? "9999").localeCompare(b.current.scheduled_at ?? "9999"));
  }
  return out;
}

export interface PastEntry { run: MeetingMock; group: MeetingGroup }
export interface PastDay { key: string; date: Date; entries: PastEntry[] }

const PAST_CAP = 8;       // initial past-meetings shown
const PAST_MORE = 20;     // how many more each "Show more" reveals

/** The past feed: each meeting's newest finished run, newest first, day-grouped. */
export function pastFeed(groups: MeetingGroup[], cap: number = PAST_CAP): PastDay[] {
  const entries: PastEntry[] = groups
    .filter((g) => g.pastRuns[0] && (g.pastRuns[0].has_recording || g.pastRuns[0].start_time))
    .map((g) => ({ run: g.pastRuns[0], group: g }))
    .sort((a, b) => (b.run.start_time ?? "").localeCompare(a.run.start_time ?? ""))
    .slice(0, cap);
  const days = new Map<string, PastDay>();
  for (const e of entries) {
    const d = e.run.start_time ? new Date(e.run.start_time) : new Date();
    const k = dayKey(d);
    let day = days.get(k);
    if (!day) { day = { key: k, date: startOfDay(d), entries: [] }; days.set(k, day); }
    day.entries.push(e);
  }
  return [...days.values()].sort((a, b) => b.date.getTime() - a.date.getTime());
}

/** ONE deviation phrase per row (the rendering law) — or null for the quiet default.
 *  `hasOwnBrief`: an unbound meeting whose brief lives as this meeting's note in the user's OWN
 *  workspace (frame-6 flow) is PREPARED — quiet, same as a bound workspace. */
export function deviationPhrase(g: MeetingGroup, hasOwnBrief = false): { text: string; tone: "live" | "danger" | "accent"; title?: string } | null {
  const m = g.current;
  if (g.phase === "live") return { text: "in meeting →", tone: "live" };
  if (m.auto_join_error) return { text: "bot couldn’t join", tone: "danger", title: m.auto_join_error };
  if (!m.native_id && !m.meeting_url) return { text: "no meeting link", tone: "danger" };
  if (!m.workspace_id && !hasOwnBrief) return { text: "no brief yet", tone: "accent" };
  return null;
}

// ── own-workspace brief notes (frame 6): ONE tree fetch feeds every row's phrase ───────────────
const OWN_TREE_POLL_MS = 60_000;
function useOwnWorkspaceTree(): string[] | null {
  const [files, setFiles] = useState<string[] | null>(null);
  useEffect(() => {
    let alive = true;
    const look = () => void listWorkspaceTree()
      .then((f) => { if (alive) setFiles(f); })
      .catch(() => { /* keep last good — a blip must not flip rows back to "no brief yet" */ });
    look();
    const t = setInterval(() => { if (document.visibilityState === "visible") look(); }, OWN_TREE_POLL_MS);
    return () => { alive = false; clearInterval(t); };
  }, []);
  return files;
}

// ── rendering ─────────────────────────────────────────────────────────────────────────────────
const label = (m: MeetingMock) => m.title_custom || m.title;

const toneColor = { live: "var(--green)", danger: "var(--danger)", accent: "var(--accent)" } as const;

function timeShort(at?: string): string {
  if (!at) return "no time set";
  try { return new Date(at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }); }
  catch { return "scheduled"; }
}

function Faces({ m }: { m: MeetingMock }) {
  const att = (m.attendees ?? []).slice(0, 3);
  if (!att.length) return null;
  const extra = (m.attendees?.length ?? 0) - att.length;
  const initials = (a: { email: string; name?: string }) =>
    (a.name ? a.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("") : a.email.slice(0, 2)).toUpperCase();
  return (
    <span style={{ display: "inline-flex", flex: "none" }}>
      {att.map((a, i) => (
        <span key={a.email} title={a.name || a.email}
          className="r-full bg-3 c-2 t-xs fw-600" style={{ width: 20, height: 20, display: "inline-flex", alignItems: "center", justifyContent: "center", border: "2px solid var(--bg)", marginLeft: i ? -6 : 0 }}>
          {initials(a)}
        </span>
      ))}
      {extra > 0 && (
        <span className="r-full bg-3 c-3 t-xs fw-600 ml-0" style={{ width: 20, height: 20, display: "inline-flex", alignItems: "center", justifyContent: "center", border: "2px solid var(--bg)" }}>+{extra}</span>
      )}
    </span>
  );
}

function EventRow({ g, ownTree }: { g: MeetingGroup; ownTree: string[] | null }) {
  const m = g.current;
  const nav = usePreviewPinTab<HTMLDivElement>(meetingTab(m));
  const hasOwnBrief = !m.workspace_id && !!ownTree
    && !!findBriefNote(ownTree, { title: label(m), nativeId: m.native_id });
  const dev = deviationPhrase(g, hasOwnBrief);
  return (
    <div onClick={nav.onClick} onDoubleClick={nav.onDoubleClick}
      className="pt-0_5 pr-0_5 pb-0_5 pl-0_5" style={{ display: "flex", alignItems: "baseline", gap: 9, cursor: "pointer", flexWrap: "wrap" }}>
      <span className="r-sm" style={{ width: 3, height: 14, alignSelf: "center", flex: "none", background: g.phase === "live" ? "var(--green)" : "var(--panel2)" }} />
      <span className="t-sm fw-500 c-1" style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label(m)}</span>
      <span className="f-mono t-xs c-3" style={{ flex: "none" }}>{timeShort(m.scheduled_at)}</span>
      {dev && (
        <span className="t-xs" title={dev.title} style={{ color: toneColor[dev.tone], borderBottom: `1px dotted ${toneColor[dev.tone]}`, flex: "none" }}>
          {dev.text}
        </span>
      )}
    </div>
  );
}

function DayRow({ day, isToday, ownTree }: { day: AgendaDay; isToday: boolean; ownTree: string[] | null }) {
  return (
    <div className="pt-3 pr-3 pb-3 pl-3" style={{ display: "grid", gridTemplateColumns: "64px 1fr", gap: "0 14px", borderTop: "1px dashed var(--line)" }}>
      <div style={{ display: "flex", gap: 6, alignItems: "baseline" }}>
        <span className="t-xl fw-600 c-1" style={{ fontVariantNumeric: "tabular-nums" }}>
          {day.date.getDate()}
        </span>
        <span className="t-xs c-3 lh-tight">
          {day.date.toLocaleString(undefined, { month: "long" })}
          {isToday && <span className="r-full bg-accent ml-0_5" style={{ display: "inline-block", width: 4, height: 4, verticalAlign: 4 }} />}
          <br />{day.date.toLocaleString(undefined, { weekday: "short" })}
        </span>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6, minWidth: 0 }}>
        {day.groups.length === 0
          ? <span className="t-xs c-3 pt-0_5 pr-0 pb-0_5 pl-0">No events today</span>
          : day.groups.map((g) => <EventRow key={g.key} g={g} ownTree={ownTree} />)}
      </div>
    </div>
  );
}

function PastLine({ m }: { m: MeetingMock }) {
  const [line, setLine] = useState<string>("");
  useEffect(() => {
    let on = true;
    if (!m.has_recording) { setLine(""); return; }
    fetchDurableTranscript(m.id)
      .then((t) => {
        if (!on) return;
        if (t.lines?.length) setLine(`${t.lines.length} lines`);
      })
      .catch(() => {});
    return () => { on = false; };
  }, [m.id, m.has_recording]);
  const dur = (() => {
    if (!m.start_time || !m.end_time) return "";
    const min = Math.round((new Date(m.end_time).getTime() - new Date(m.start_time).getTime()) / 60000);
    return min > 0 ? `${min}m` : "";
  })();
  const when = m.start_time
    ? new Date(m.start_time).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : "";
  return <>{[when, dur, line].filter(Boolean).join(" · ")}</>;
}

function PastRow({ e, reviewedIds }: { e: PastEntry; reviewedIds: Set<string> }) {
  const run = e.run;
  const layout = useService(LayoutServiceId);
  const open = () => { markReviewed(run.id); layout.openTab(meetingTab(run)); };
  const unreviewed = !reviewedIds.has(run.id);
  const phrase = run.has_recording
    ? (unreviewed ? { text: "recap ready", color: "var(--accent)" } : null)
    : { text: "nothing captured", color: "var(--t3)" };
  return (
    <div onClick={open}
      className="pt-1_5 pr-2 pb-1_5 pl-2 r-md" style={{ display: "grid", gridTemplateColumns: "auto 1fr auto", alignItems: "center", gap: 10, cursor: "pointer" }}
      onMouseEnter={(ev) => (ev.currentTarget.style.background = "var(--panel)")}
      onMouseLeave={(ev) => (ev.currentTarget.style.background = "transparent")}>
      <Faces m={run.attendees?.length ? run : e.group.current} />
      <span style={{ display: "flex", gap: 9, alignItems: "baseline", minWidth: 0, flexWrap: "wrap" }}>
        <span className="t-sm fw-500 c-1" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {label(run)}
        </span>
        {phrase && (
          <span className="t-xs" style={{ color: phrase.color, borderBottom: `1px dotted ${phrase.color}`, flex: "none" }}>
            {phrase.text}
          </span>
        )}
      </span>
      <span className="f-mono t-xs c-3" style={{ flex: "none" }}><PastLine m={run} /></span>
    </div>
  );
}

// ── the tab ───────────────────────────────────────────────────────────────────────────────────
function TodayView() {
  const meetings = useLiveMeetings();
  const reviewedIds = useReviewed();
  const ownTree = useOwnWorkspaceTree();
  const [weekOffset, setWeekOffset] = useState(0);
  const [pastCap, setPastCap] = useState(PAST_CAP);
  const now = new Date();
  const groups = groupMeetings(meetings);
  const days = agendaWindow(groups, now, weekOffset);
  const past = pastFeed(groups, pastCap);
  // Total past meetings eligible for the feed (same predicate pastFeed slices by) — drives "Show more".
  const pastTotal = groups.filter((g) => g.pastRuns[0] && (g.pastRuns[0].has_recording || g.pastRuns[0].start_time)).length;
  const todayKey = dayKey(now);
  const empty = meetings.length === 0;
  const pager = { background: "none", border: "1px solid var(--line)", color: "var(--t2)", borderRadius: 6,
    width: 24, height: 24, cursor: "pointer", fontSize: 13, lineHeight: 1 } as const;
  return (
    <div className="pt-4 pr-5 pb-4 pl-5" style={{ height: "100%", overflowY: "auto" }}>
      <div style={{ maxWidth: 720 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span className="t-lg fw-600 c-1" style={{ flex: 1 }}>Coming up</span>
          {weekOffset > 0 && (
            <span className="f-mono t-xs c-3">
              {days[0]?.date.toLocaleDateString(undefined, { month: "short", day: "numeric" }) ?? ""} →
            </span>
          )}
          <button aria-label="previous week" style={{ ...pager, opacity: weekOffset === 0 ? 0.4 : 1 }}
            disabled={weekOffset === 0} onClick={() => setWeekOffset((v) => Math.max(0, v - 1))}>‹</button>
          <button aria-label="next week" style={pager} onClick={() => setWeekOffset((v) => Math.min(8, v + 1))}>›</button>
        </div>

        {empty ? (
          /* user onboarding, frame 4: three paths (calendar primary / plan / drop bot) */
          <MeetingsOnboarding variant="full" />
        ) : (
          <>
            {/* the STANDING calendar affordance — stays while this user has no calendar connected */}
            <MeetingsOnboarding variant="slim" />
            <div className="mt-3 bd r-lg bg-2">
              {days.length === 0
                ? <div className="pt-3 pr-4 pb-3 pl-4 t-xs c-3">Nothing this week.</div>
                : days.map((d) => <DayRow key={d.key} day={d} isToday={d.key === todayKey} ownTree={ownTree} />)}
            </div>
          </>
        )}

        {past.map((day) => (
          <div key={day.key}>
            <div className="f-mono t-xs c-3 mt-4 mr-0 mb-1 ml-0" style={{ letterSpacing: ".1em", textTransform: "uppercase" }}>
              {day.date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}
            </div>
            {day.entries.map((e) => <PastRow key={e.run.id} e={e} reviewedIds={reviewedIds} />)}
          </div>
        ))}

        {pastCap < pastTotal && (
          <button onClick={() => setPastCap((c) => c + PAST_MORE)}
            className="bg-none bd c-2 r-md pt-1_5 pr-3 pb-1_5 pl-3 t-xs mt-3" style={{ cursor: "pointer" }}>
            Show more ({pastTotal - pastCap} older)
          </button>
        )}

        {!empty && (
          <div className="t-xs c-3 mt-6 mr-0_5 mb-2 ml-0_5 lh-snug">
            Older meetings live in Knowledge — ask the agent about anything that was said or decided.
          </div>
        )}
      </div>
    </div>
  );
}

registerTab("today", TodayView);
