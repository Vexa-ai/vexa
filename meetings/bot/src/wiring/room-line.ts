/**
 * One log line a minute that tells a quiet room from a bot that hears nothing: how many people the page shows, how
 * often it marked one of them as speaking, and what sound came. Numbers only: no name and no word ever enters it.
 *
 * It listens in on the activity record and passes every report on unchanged, so it takes no part in when a bot leaves.
 */
import type { RemoteAudioActivityTap } from '../orchestrator/aloneness/index.js';

export const ROOM_LINE_EVERY_MS = 60_000;

export interface RoomLine {
  /** The record, with this line listening. */
  activity: RemoteAudioActivityTap;
  /** What the time since the last line showed. A number nobody reported in that time is `?`: unknown, not zero. */
  line(): string;
  /** Print the line every minute once capture was ready. Returns the stop. */
  start(): () => void;
}

export function createRoomLine(record: RemoteAudioActivityTap, log: (line: string) => void = console.log): RoomLine {
  let ready = false;
  let people: number | undefined, tracks: number | undefined, live: number | undefined;
  let marks = 0, frames = 0, loudest = 0;

  const line = (): string => {
    const said = (n?: number): string => (n === undefined ? '?' : String(n));
    const text = `[ROOM] people=${said(people)} speaking_marks=${marks} tracks=${said(tracks)} tracks_live=${said(live)}`
      + ` frames=${frames} loudest_rms=${loudest.toFixed(4)}`;
    people = tracks = live = undefined;
    marks = frames = loudest = 0;
    return text;
  };

  return {
    line,
    activity: {
      ...record,
      ready() { ready = true; record.ready(); },
      observeRemoteEnergy(energy) {
        frames++;
        if (energy > loudest) loudest = energy;
        record.observeRemoteEnergy(energy);
      },
      observeStreamPresence(count, quiet, held) {
        if (Number.isFinite(count)) live = count;
        if (Number.isFinite(held)) tracks = held;
        record.observeStreamPresence?.(count, quiet, held);
      },
      observeRosterScan(scan) {
        if (Number.isFinite(scan?.participants)) people = scan.participants;
        record.observeRosterScan?.(scan);
      },
      observeSpeakingMark() { marks++; },
    },
    start() {
      const timer = setInterval(() => { if (ready) log(line()); }, ROOM_LINE_EVERY_MS);
      timer.unref?.();   // a log line never holds the process open
      return () => clearInterval(timer);
    },
  };
}
