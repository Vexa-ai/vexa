import { render, screen, cleanup, waitFor, fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ScreenRecording } from "../ScreenRecording";

const { made } = vi.hoisted(() => ({ made: [] as { url?: string; destroyed?: boolean }[] }));
vi.mock("hls.js", () => ({
  default: class {
    static isSupported() { return true; }
    static Events = { ERROR: "error" };
    me: { url?: string; destroyed?: boolean } = {};
    constructor() { made.push(this.me); }
    on() {}
    loadSource(url: string) { this.me.url = url; }
    attachMedia() {}
    destroy() { this.me.destroyed = true; }
  },
}));
afterEach(() => { cleanup(); made.length = 0; vi.restoreAllMocks(); });

it("plays through hls.js where the browser cannot, and lets it go on leaving", async () => {
  vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
  const { unmount } = render(<ScreenRecording recordingId={7} />);
  await waitFor(() => expect(made[0]?.url).toBe("/api/recordings/7/hls/playlist.m3u8"));
  unmount();
  expect(made[0].destroyed).toBe(true);
});

it("plays natively where the browser can, and says so when it cannot be played", () => {
  vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("maybe");
  render(<ScreenRecording recordingId={7} />);
  const video = screen.getByLabelText("Screen recording") as HTMLVideoElement;
  expect(video.getAttribute("src")).toBe("/api/recordings/7/hls/playlist.m3u8");
  expect(made).toEqual([]);
  fireEvent.error(video);
  expect(screen.getByRole("alert").textContent).toContain("could not be played");
});
