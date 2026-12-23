import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Attendance } from "../Attendance";
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const person = (key: string, name: string, from: string, to: string) =>
  ({ participant_key: key, display_name: name, first_seen_at: from, last_seen_at: to });

function open() {
  const details = document.querySelector("details")!;
  details.open = true;
  fireEvent(details, new Event("toggle"));
}

it("reads the names only when opened and lists them in order of arrival", async () => {
  const fetcher = vi.fn(async () => Response.json({ retained_context: { participants: [
    person("p2", "Marcus", "2026-07-27T10:30:00Z", "2026-07-27T10:45:00Z"),
    person("p1", "Priya", "2026-07-27T10:00:00Z", "2026-07-27T11:00:00Z"),
  ] } }));
  vi.stubGlobal("fetch", fetcher);
  render(<Attendance meetingId="7" count={2} />);
  expect(screen.getByText("2 attended")).toBeTruthy();
  expect(fetcher).not.toHaveBeenCalled();
  open();
  await screen.findByText("Priya");
  expect(fetcher).toHaveBeenCalledWith("/api/meetings/7");
  expect([...document.querySelectorAll("tbody td:first-child")].map(td => td.textContent)).toEqual(["Priya", "Marcus"]);
});

it("says so when the list cannot be read", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 500 })));
  render(<Attendance meetingId="7" count={2} />);
  open();
  expect((await screen.findByRole("alert")).textContent).toContain("Could not load");
});
