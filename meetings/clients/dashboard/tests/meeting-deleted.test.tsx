import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

/** A meeting whose owner deleted it opens as a plain page that says so, with the way back to the
 *  list. Only the API's answer for a deleted meeting does this: an unknown meeting, a refused one
 *  and a broken server keep their own error pages. */
const answer: { failure?: unknown } = {};

vi.mock("@/lib/api", () => {
  class VexaAPIError extends Error {
    constructor(message: string, public status: number, public details?: unknown) {
      super(message);
    }
  }
  return {
    VexaAPIError,
    vexaAPI: {
      getMeetingWithTranscripts: async () => {
        throw answer.failure;
      },
    },
  };
});

import { VexaAPIError } from "@/lib/api";
import { useMeetingsStore } from "@/stores/meetings-store";
import { MeetingDeleted } from "@/components/meetings/meeting-deleted";

const DELETED = { detail: { error: "transcript_deleted", meeting_id: 7, message: "deleted by its owner" } };

const open = async (status: number, details: unknown) => {
  answer.failure = new (VexaAPIError as unknown as new (m: string, s: number, d?: unknown) => Error)(
    "refused", status, details);
  await useMeetingsStore.getState().fetchTranscripts("google_meet", "abc-defg-hij", "7");
  const { meetingDeleted, error } = useMeetingsStore.getState();
  return { meetingDeleted, error };
};

beforeEach(() => {
  useMeetingsStore.getState().clearCurrentMeeting();
  useMeetingsStore.setState({ error: null });
});

describe("opening a meeting that was deleted", () => {
  it("is told apart from an error", async () => {
    expect(await open(410, DELETED)).toEqual({ meetingDeleted: true, error: null });
  });

  it.each([
    ["an unknown meeting", 404, { detail: "Meeting not found" }],
    ["a refused one", 403, { detail: "Forbidden" }],
    ["a broken server", 500, { detail: "Internal Server Error" }],
    ["another 410", 410, { detail: { error: "another" } }],
  ])("%s keeps its own error page", async (_name, status, details) => {
    expect(await open(status, details)).toEqual({ meetingDeleted: false, error: "refused" });
  });

  it("is forgotten when another meeting opens", async () => {
    await open(410, DELETED);
    useMeetingsStore.getState().clearCurrentMeeting();
    expect(useMeetingsStore.getState().meetingDeleted).toBe(false);
  });

  it("shows a plain page with the way back to the list", () => {
    const page = renderToStaticMarkup(createElement(MeetingDeleted));
    expect(page).toContain("This meeting was deleted");
    expect(page).toContain("Its transcript and recording are gone.");
    expect(page).toContain('href="/meetings"');
    expect(page).not.toContain("Something went wrong");
    expect(page).not.toMatch(/[\s"](text|bg)-destructive/); // no red text or panel
  });
});
