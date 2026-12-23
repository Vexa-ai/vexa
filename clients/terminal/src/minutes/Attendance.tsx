"use client";
/** Who was in a finished meeting: name, first seen, last seen, in order of arrival. Shown only when
 *  the meeting has such a record; the names are read when the section is opened. */
import { useState } from "react";

type Person = { participant_key: string; display_name: string; first_seen_at: string; last_seen_at: string };

function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function Attendance({ meetingId, count }: { meetingId: string; count: number }) {
  const [people, setPeople] = useState<Person[]>();
  const [error, setError] = useState("");
  async function load() {
    if (people) return;
    setError("");
    try {
      const r = await fetch(`/api/meetings/${encodeURIComponent(meetingId)}`);
      if (!r.ok) throw new Error();
      const list: Person[] = (await r.json()).retained_context?.participants ?? [];
      setPeople([...list].sort((a, b) => a.first_seen_at.localeCompare(b.first_seen_at)));
    } catch { setError("Could not load who attended."); }
  }
  return <details className="vx-mc-note" onToggle={(e) => { if (e.currentTarget.open) void load(); }}>
    <summary>{count} attended</summary>
    {error && <span role="alert" data-tone="danger">{error}</span>}
    {people && <table>
      <thead><tr><th scope="col">Name</th><th scope="col">First seen</th><th scope="col">Last seen</th></tr></thead>
      <tbody>{people.map((p) => <tr key={p.participant_key}>
        <td>{p.display_name}</td><td>{clock(p.first_seen_at)}</td><td>{clock(p.last_seen_at)}</td>
      </tr>)}</tbody>
    </table>}
  </details>;
}
