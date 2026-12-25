"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ConnectionError, ConnectionErrorReason, DisconnectReason, Room, RoomEvent } from "livekit-client";
import type { JoinedCall } from "@/lib/call/doors";
import { stateOf, type CallState } from "@/lib/call/people";

export interface Devices {
  microphone: boolean;
  camera: boolean;
  microphoneId?: string;
  cameraId?: string;
}

/** Why the page is no longer in the call. */
export type Left = "you" | "ended" | "removed" | "elsewhere" | "lost" | "full";

const LEFT_FOR: Partial<Record<DisconnectReason, Left>> = {
  [DisconnectReason.CLIENT_INITIATED]: "you",
  [DisconnectReason.ROOM_DELETED]: "ended",
  [DisconnectReason.PARTICIPANT_REMOVED]: "removed",
  [DisconnectReason.DUPLICATE_IDENTITY]: "elsewhere",
};

/** How many times the page opens a connection to the call before it says the connection was lost. */
export const CONNECT_TRIES = 2;

/** Why a connection did not open: the call is full, the server refused this person, or the connection itself failed
 * (worth one more try on a fresh connection). */
export function whyNotConnected(error: unknown): "full" | "refused" | "failed" {
  if (!(error instanceof ConnectionError) || error.reason !== ConnectionErrorReason.NotAllowed) return "failed";
  return /full|max(imum)? participants|participant limit/i.test(error.message) ? "full" : "refused";
}

/** Opens the connection, once more when the first one fails. "in", or why the page is not in the call; null when the
 * page stopped wanting it meanwhile. */
export async function openConnection(connect: () => Promise<void>, wanted: () => boolean): Promise<"in" | "lost" | "full" | null> {
  for (let tried = 1; ; tried++) {
    try {
      await connect();
      return wanted() ? "in" : null;
    } catch (error) {
      if (!wanted()) return null;
      const why = whyNotConnected(error);
      if (why === "full") return "full";
      if (why === "refused" || tried >= CONNECT_TRIES) return "lost";
    }
  }
}

/** Everything that changes what the page draws. */
const REDRAW = [
  RoomEvent.ParticipantConnected, RoomEvent.ParticipantDisconnected, RoomEvent.ActiveSpeakersChanged,
  RoomEvent.TrackMuted, RoomEvent.TrackUnmuted, RoomEvent.TrackSubscribed, RoomEvent.TrackUnsubscribed,
  RoomEvent.LocalTrackPublished, RoomEvent.LocalTrackUnpublished, RoomEvent.ParticipantAttributesChanged,
  RoomEvent.ParticipantNameChanged, RoomEvent.RoomMetadataChanged,
] as const;

/** Which device failed, in words a person can act on. */
function deviceTrouble(what: string, error: unknown): string {
  // Browsers hand out devices only to pages opened over https, or on this very computer.
  if (!navigator.mediaDevices) return `The ${what} needs a secure address. Open this page over https.`;
  const name = error instanceof Error ? error.name : "";
  if (name === "NotAllowedError") return `Your browser does not let this page use the ${what}. Allow it in the address bar.`;
  if (name === "NotFoundError") return `No ${what} was found.`;
  return `The ${what} did not start. Another program may be using it.`;
}

/** The call: connects on mount with the token it was given, and leaves on unmount. */
export function useCall(joined: JoinedCall, devices: Devices, onLeft: (why: Left) => void) {
  const [room] = useState(
    () =>
      new Room({
        adaptiveStream: true,
        dynacast: true,
        audioCaptureDefaults: {
          echoCancellation: true, noiseSuppression: true, autoGainControl: true, deviceId: devices.microphoneId,
        },
        videoCaptureDefaults: { deviceId: devices.cameraId },
        // Speech at 32 kbit/s, sent twice over, so that a lossy network costs no words.
        publishDefaults: { dtx: true, red: true, audioPreset: { maxBitrate: 32_000 } },
      })
  );
  const [state, setState] = useState<CallState>(() => stateOf(room));
  const [connection, setConnection] = useState<"connecting" | "in" | "reconnecting">("connecting");
  const [silent, setSilent] = useState(false);
  const [trouble, setTrouble] = useState<string | null>(null);
  const left = useRef(onLeft);
  const first = useRef({ joined, devices });
  useEffect(() => {
    left.current = onLeft;
  }, [onLeft]);

  useEffect(() => {
    let mounted = true;
    // Only a call the page got into can be left: a connection that never opened is told by the try itself.
    let inCall = false;
    const redraw = () => setState(stateOf(room));
    for (const event of REDRAW) room.on(event, redraw);
    room.on(RoomEvent.Reconnecting, () => setConnection("reconnecting"));
    room.on(RoomEvent.Reconnected, () => setConnection("in"));
    room.on(RoomEvent.AudioPlaybackStatusChanged, () => setSilent(!room.canPlaybackAudio));
    room.on(RoomEvent.Disconnected, (reason) => {
      if (mounted && inCall) left.current((reason !== undefined && LEFT_FOR[reason]) || "lost");
    });

    const { joined: call, devices: wanted } = first.current;
    const turnOn = async (what: string, on: () => Promise<unknown>) => {
      try {
        await on();
      } catch (error) {
        if (mounted) setTrouble(deviceTrouble(what, error));
      }
    };
    // Deferred by a tick: a development double mount leaves before it ever connects.
    const start = setTimeout(async () => {
      // A failed connect leaves the room disconnected; the next connect makes a new signal and media connection.
      const got = await openConnection(() => room.connect(call.url, call.token), () => mounted);
      if (got === null) return;
      if (got !== "in") return left.current(got);
      inCall = true;
      setConnection("in");
      redraw();
      if (wanted.microphone) await turnOn("microphone", () => room.localParticipant.setMicrophoneEnabled(true));
      if (wanted.camera && mounted) await turnOn("camera", () => room.localParticipant.setCameraEnabled(true));
    }, 0);
    return () => {
      mounted = false;
      clearTimeout(start);
      room.removeAllListeners();
      void room.disconnect();
    };
  }, [room]);

  const attempt = useCallback(async (what: string, step: () => Promise<unknown>) => {
    setTrouble(null);
    try {
      await step();
    } catch (error) {
      // Closing the browser's own "choose what to share" window is a choice, not a fault.
      if (what !== "screen" || !(error instanceof Error && error.name === "NotAllowedError")) {
        setTrouble(deviceTrouble(what, error));
      }
    }
    setState(stateOf(room));
  }, [room]);

  return {
    state,
    connection,
    /** The browser holds the sound back until the person presses something. */
    silent,
    trouble,
    setTrouble,
    hear: () => room.startAudio(),
    setMicrophone: (on: boolean) => attempt("microphone", () => room.localParticipant.setMicrophoneEnabled(on)),
    setCamera: (on: boolean) => attempt("camera", () => room.localParticipant.setCameraEnabled(on)),
    setScreen: (on: boolean) =>
      attempt("screen", () =>
        room.localParticipant.setScreenShareEnabled(on, {
          audio: true, systemAudio: "include", suppressLocalAudioPlayback: false,
        })
      ),
    leave: () => room.disconnect(),
  };
}
