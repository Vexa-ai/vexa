import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

/** Try again on a failed meetings list asks for the same list the filters show: planned
 *  meetings stay out, and the button's click is not taken for the filters. */
const fetchMeetings = vi.fn(async () => undefined);
let retry: ((event?: unknown) => void) | undefined;

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => undefined }) }));
vi.mock("@/hooks/use-pending-meeting", () => ({ usePendingMeeting: () => undefined }));
vi.mock("@/components/ui/error-state", () => ({
  ErrorState: (props: { onRetry?: (event?: unknown) => void }) => {
    retry = props.onRetry;
    return null;
  },
}));
vi.mock("@/stores/meetings-store", () => ({
  useMeetingsStore: () => ({
    meetings: [],
    isLoadingMeetings: false,
    isLoadingMore: false,
    hasMore: false,
    fetchMeetings,
    fetchMoreMeetings: async () => undefined,
    hydrateMeetings: () => undefined,
    error: "Could not load your meetings. Please try again.",
    subscriptionRequired: false,
  }),
}));

import MeetingsClient from "@/app/meetings/meetings-client";

describe("trying the meetings list again after it failed", () => {
  it("keeps planned meetings out", () => {
    renderToStaticMarkup(createElement(MeetingsClient, {
      initialPage: { state: "fallback", meetings: [], hasMore: false },
    }));
    expect(retry).toBeTypeOf("function");

    retry!({ type: "click", target: {} }); // what the button hands its handler
    expect(fetchMeetings).toHaveBeenCalledTimes(1);
    expect(fetchMeetings).toHaveBeenCalledWith({
      search: undefined,
      status: undefined,
      platform: undefined,
      exclude_planned: true,
    });
  });
});
