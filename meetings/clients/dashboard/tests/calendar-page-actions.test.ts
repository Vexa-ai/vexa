import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { elements, hooks, render, reset, settle, text } from "./fake-react";

vi.mock("react", async (actual) => ({ ...(await actual<typeof import("react")>()), ...hooks }));

const toast = { success: vi.fn(), warning: vi.fn(), error: vi.fn() };
vi.mock("sonner", () => ({ toast }));

const calendar = (id: string, name: string) => ({
  id, name, ics_url_masked: "https://calendar.test/…", auto_join: true, bot_name: "Vexa",
});
const planned = (id: number, source: ReturnType<typeof calendar>) => ({
  id, platform: "google_meet", platform_specific_id: `abc-defg-${id}`, status: "scheduled",
  data: {
    scheduled_at: new Date(Date.now() + 3_600_000 * id).toISOString(), title: `Meeting ${id}`,
    calendar_sources: [{ id: source.id, name: source.name, bot_name: "Vexa", auto_join: true }],
  },
});

const WORK = calendar("work", "Work");
const HOME = calendar("home", "Home");
let calendars: ReturnType<typeof calendar>[];
let meetings: ReturnType<typeof planned>[];
const calendarAPI = {
  list: vi.fn(async () => calendars),
  status: vi.fn(async () => ({})),
  update: vi.fn(async (id: string, change: object) => ({ ...calendars.find((c) => c.id === id)!, ...change })),
  sync: vi.fn(async (): Promise<object> => ({ last_sync: "2026-01-01T10:00:00Z" })),
  disconnect: vi.fn(async (id: string) => {
    calendars = calendars.filter((c) => c.id !== id);
    meetings = meetings.filter((m) => m.data.calendar_sources[0].id !== id);
  }),
  create: vi.fn(),
};
vi.mock("@/lib/calendar-api", () => ({ calendarAPI }));
vi.mock("@/lib/api", () => ({ vexaAPI: { getMeetings: async () => ({ meetings }) } }));

beforeEach(() => {
  reset();
  calendars = [WORK, HOME];
  meetings = [planned(1, WORK), planned(2, HOME)];
  vi.clearAllMocks();
  vi.stubGlobal("window", { confirm: () => true });
});
afterEach(() => vi.unstubAllGlobals());

async function page() {
  const { default: CalendarPage } = await import("@/app/calendar/page");
  const draw = () => render(() => CalendarPage());
  draw();
  await settle();
  return draw;
}

/** Presses the first control whose text is `label` and that holds `handler`, then draws the page again. */
async function press(draw: () => ReactNode, label: string, handler = "onClick", arg?: unknown) {
  const control = elements(draw()).find((el) => text(el.props.children as never).trim() === label.trim() && typeof el.props[handler] === "function");
  if (!control) throw new Error(`no ${label}`);
  (control.props[handler] as (a: unknown) => void)(arg);
  await settle();
  return text(draw());
}

describe("saving a calendar's bot name when its sync fails", () => {
  it("shows the warning alone, not a success after it", async () => {
    const draw = await page();
    calendarAPI.sync.mockRejectedValueOnce(new Error("feed unreachable"));
    await press(draw, "Save");
    expect(toast.warning).toHaveBeenCalledTimes(1);
    expect(toast.success).not.toHaveBeenCalled();
  });
});

describe("the upcoming meetings on the calendar page", () => {
  it("lose a calendar's meetings when it is disconnected", async () => {
    const draw = await page();
    expect(text(draw())).toContain("Meeting 1");
    const shown = await press(draw, "Disconnect");
    expect(shown).not.toContain("Meeting 1");
    expect(shown).toContain("Meeting 2");
  });

  it("gain the meetings a Sync now brings", async () => {
    const draw = await page();
    meetings = [...meetings, planned(3, WORK)];
    expect(await press(draw, "Sync now")).toContain("Meeting 3");
  });

  it("lose a calendar's meetings when its auto-join is switched off", async () => {
    const draw = await page();
    meetings = [planned(2, HOME)];
    const toggle = elements(draw()).find((el) => typeof el.props.onCheckedChange === "function" && "disabled" in el.props)!;
    (toggle.props.onCheckedChange as (checked: boolean) => void)(false);
    await settle();
    expect(text(draw())).not.toContain("Meeting 1");
  });

  it("keep a bot name typed and not saved yet", async () => {
    const draw = await page();
    const field = elements(draw()).find((el) => el.props.id === "bot-name-home")!;
    (field.props.onChange as (e: object) => void)({ target: { value: "Typed, not saved" } });
    await press(draw, "Sync now");
    expect(elements(draw()).find((el) => el.props.id === "bot-name-home")!.props.value).toBe("Typed, not saved");
  });

  it("take a bot name changed elsewhere into a field nobody typed into", async () => {
    const draw = await page();
    calendars = [WORK, { ...HOME, bot_name: "Changed elsewhere" }];
    await press(draw, "Sync now");
    expect(elements(draw()).find((el) => el.props.id === "bot-name-home")!.props.value).toBe("Changed elsewhere");
  });

  it("are loaded again after a bot name is saved, also when its sync fails", async () => {
    const draw = await page();
    meetings = [planned(2, HOME)];
    calendarAPI.sync.mockRejectedValueOnce(new Error("feed unreachable"));
    expect(await press(draw, "Save")).not.toContain("Meeting 1");
  });
});
