import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { elements, hooks, render, reset, text } from "./fake-react";

vi.mock("react", async (actual) => ({ ...(await actual<typeof import("react")>()), ...hooks }));

/** An <audio> whose every load fails. */
class BrokenAudio {
  handlers: Record<string, (() => void)[]> = {};
  loads = 0;
  readyState = 0;
  currentTime = 0;
  duration = NaN;
  paused = true;
  addEventListener(type: string, fn: () => void) { (this.handlers[type] ??= []).push(fn); }
  removeEventListener() {}
  fail() { for (const fn of this.handlers.error ?? []) fn(); }
  load() { this.loads += 1; }
  play() { return Promise.reject(new Error("no source")); }
  pause() {}
}

beforeEach(() => {
  reset();
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.stubGlobal("HTMLMediaElement", { HAVE_METADATA: 1, HAVE_CURRENT_DATA: 2 });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a recording whose link is broken or expired", () => {
  it("is asked for twice more, then the player stops and says it could not load it", async () => {
    const { AudioPlayer } = await import("@/components/recording/audio-player");
    const player = AudioPlayer as unknown as { render: (props: object, ref: null) => ReactNode };
    const audio = new BrokenAudio();
    const draw = () => render(() => player.render({ src: "https://storage.test/expired.webm" }, null), (tree) => {
      const tag = elements(tree).find((el) => el.type === "audio")!;
      (tag.props.ref as { current: unknown }).current = audio;
    });

    draw();
    for (let i = 0; i < 6; i++) {
      audio.fail();
      await vi.advanceTimersByTimeAsync(5_000);
    }

    expect(audio.loads).toBe(2);
    const drawn = elements(draw());
    expect(drawn.some((el) => text(el.props.children as never) === "Could not load the audio.")).toBe(true);
    const play = drawn.find((el) => typeof el.props.onClick === "function" && "disabled" in el.props)!;
    expect(play.props.disabled).toBe(true);
  });
});
