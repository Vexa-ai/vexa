"use client";

import { useState } from "react";
import { Captions, CaptionsOff, Mic, MicOff, MonitorUp, PhoneOff, Users, Video, VideoOff, Volume2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Toaster } from "@/components/ui/sonner";
import { useCall, type Devices, type Left } from "@/hooks/use-call";
import { withBasePath } from "@/lib/base-path";
import { callDoors, type JoinedCall } from "@/lib/call/doors";
import type { CallState } from "@/lib/call/people";
import { PeopleList } from "./people-list";
import { Stage } from "./stage";
import { Sound } from "./track";

/** The call itself: the stage, the sound, and one row of controls that fits a phone. */
export function CallRoom({ joined, devices, invite, onInvite, onLeft, onChoice }: {
  joined: JoinedCall;
  devices: Devices;
  invite: string;
  onInvite: (invite: string) => void;
  onLeft: (why: Left) => void;
  /** The person's choice about their words, once the server has saved it. */
  onChoice: (transcribe: boolean) => void;
}) {
  const call = useCall(joined, devices, onLeft);
  const { people, sound, meetingId } = call.state;
  const me = people[0];
  const lastSpeaker = useLastSpeaker(call.state);
  const canShare = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getDisplayMedia;

  const choose = async () => {
    const transcribe = !me.transcribed;
    try {
      await callDoors.choose(joined.room, joined.seat, transcribe);
      onChoice(transcribe);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Your choice was not saved. Try again.");
    }
  };
  const endForEveryone = () =>
    callDoors.end(joined.room).catch((error: Error) => toast.error(error.message));

  return (
    <main className="flex h-dvh flex-col gap-2 bg-background p-2">
      <Status state={call.state} connection={call.connection} />
      {call.trouble && (
        <p role="alert" className="flex items-center justify-between gap-2 rounded-md bg-destructive/10 px-3 py-2 text-sm">
          {call.trouble}
          <Button size="sm" variant="ghost" onClick={() => call.setTrouble(null)}>Close</Button>
        </p>
      )}
      <Stage people={people} lastSpeaker={lastSpeaker} />
      {sound.map(({ id, track }) => <Sound key={id} track={track} />)}
      {call.silent && (
        <Button className="self-center" onClick={() => void call.hear()}><Volume2 /> Turn on the sound</Button>
      )}
      <div className="flex flex-wrap items-center justify-center gap-2 pb-[env(safe-area-inset-bottom)]">
        <Control label={me.microphone ? "Mute" : "Unmute"} off={!me.microphone} onClick={() => call.setMicrophone(!me.microphone)}>
          {me.microphone ? <Mic /> : <MicOff />}
        </Control>
        <Control label={me.camera ? "Turn the camera off" : "Turn the camera on"} off={!me.camera} onClick={() => call.setCamera(!me.camera)}>
          {me.camera ? <Video /> : <VideoOff />}
        </Control>
        {canShare && (
          <Control label={me.screen ? "Stop sharing your screen" : "Share your screen"} on={!!me.screen} onClick={() => call.setScreen(!me.screen)}>
            <MonitorUp />
          </Control>
        )}
        {joined.transcribed && (
          <Control label={me.transcribed ? "Stop transcribing my words" : "Transcribe my words"} off={!me.transcribed} onClick={choose}>
            {me.transcribed ? <Captions /> : <CaptionsOff />}
          </Control>
        )}
        <Popover>
          <PopoverTrigger asChild>
            <Button variant="secondary" size="lg" aria-label="People and link"><Users /> {people.length}</Button>
          </PopoverTrigger>
          <PopoverContent className="w-80 max-w-[calc(100vw-1rem)]">
            <PeopleList room={joined.room} people={people} invite={invite} owner={joined.owner} onInvite={onInvite} />
            {joined.owner && (
              <div className="mt-4 flex flex-wrap gap-2 border-t pt-4">
                {meetingId !== null && (
                  <Button size="sm" variant="outline" asChild>
                    <a href={withBasePath(`/meetings/${meetingId}`)} target="_blank" rel="noopener">Transcript</a>
                  </Button>
                )}
                <Button size="sm" variant="destructive" onClick={endForEveryone}>End for everyone</Button>
              </div>
            )}
          </PopoverContent>
        </Popover>
        <Button variant="destructive" size="lg" aria-label="Leave the call" onClick={() => void call.leave()}><PhoneOff /></Button>
      </div>
      <Toaster position="top-center" />
    </main>
  );
}

function Status({ state, connection }: { state: CallState; connection: string }) {
  const words = connection === "connecting" ? "Joining…" : connection === "reconnecting" ? "Reconnecting…" : null;
  return (
    <p role="status" className="flex items-center justify-center gap-1.5 text-xs text-muted-foreground">
      {words ?? (state.transcribed && !state.transcriptionEnded ? (
        <><Captions className="size-3.5" /> This call is transcribed</>
      ) : (
        <><CaptionsOff className="size-3.5" /> {state.transcriptionEnded ? "The transcription has ended" : "This call is not transcribed"}</>
      ))}
    </p>
  );
}

function Control({ label, on = false, off = false, onClick, children }: {
  label: string;
  on?: boolean;
  off?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <Button size="icon-lg" variant={off ? "destructive" : on ? "default" : "secondary"} aria-label={label} title={label}
      onClick={onClick}>
      {children}
    </Button>
  );
}

/** Whoever spoke last stays first, so tiles do not jump at every pause. */
function useLastSpeaker({ people }: CallState): string | null {
  const speaking = people.find((person) => !person.self && person.speaking)?.id ?? null;
  const [last, setLast] = useState<string | null>(null);
  if (speaking && speaking !== last) setLast(speaking);
  return last;
}
