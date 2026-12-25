"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Logo } from "@/components/ui/logo";
import { CallError, NEW_CALL as NEW, ROOM, callDoors, callLink, callToJoin, type CallNotice, type JoinedCall } from "@/lib/call/doors";
import { withBasePath } from "@/lib/base-path";
import type { Devices, Left } from "@/hooks/use-call";
import { CallRoom } from "./call-room";
import { Lobby, type LobbyChoice } from "./lobby";


/** What the page needs before it can offer to join. */
interface Opened {
  room: string;
  invite: string;
  me: { email: string; name: string } | null;
  notice: CallNotice;
}

type Phase =
  | { at: "opening" }
  | { at: "closed"; why: string; signIn?: boolean }
  | { at: "lobby" }
  | { at: "in"; joined: JoinedCall; devices: Devices }
  | { at: "left"; why: Left; note?: string };

const LEFT_WORDS: Record<Left, string> = {
  you: "You left the call.",
  ended: "The call has ended.",
  removed: "The host removed you from the call.",
  elsewhere: "You joined this call from another tab or device.",
  lost: "The connection to the call was lost.",
};

/** The room's address holds its secret, so a reload and a copied address both open the same call. */
function openHere(room: string, invite: string) {
  window.history.replaceState(null, "", callLink("", room, invite));
}

/** A guest's proof of who they were in this call, so a reload does not make them a second person. */
const seats = {
  of: (room: string) => window.sessionStorage.getItem(`vexa-call-seat:${room}`) ?? undefined,
  keep: (room: string, seat: string) => window.sessionStorage.setItem(`vexa-call-seat:${room}`, seat),
};

async function open(room: string): Promise<Opened> {
  const me = await callDoors.me();
  if (room === NEW) {
    if (!me) throw new CallError("Sign in to start a call.", 401);
    const settings = await callDoors.settings();
    if (!settings.deployed) throw new CallError("Calls are not set up on this server.", 503);
    return { room, invite: "", me, notice: { transcribed: true, shared_screen_transcribed: !!settings.shared_screen_transcribed } };
  }
  if (!ROOM.test(room)) throw new CallError("This call has ended, or the link is not valid.", 404);
  let invite = window.location.hash.slice(1);
  if (!invite && me) {
    invite = await callDoors.link(room);
    openHere(room, invite);
  }
  return { room, invite, me, notice: await callDoors.look(room, invite) };
}

export function CallPage({ room }: { room: string }) {
  const [opened, setOpened] = useState<Opened | null>(null);
  const [phase, setPhase] = useState<Phase>({ at: "opening" });
  // What the person chose, in the lobby and since: joining again keeps it, their choice about transcription first of all.
  const chosen = useRef<LobbyChoice | null>(null);

  useEffect(() => {
    let current = true;
    open(room)
      .then((call) => {
        if (!current) return;
        setOpened(call);
        setPhase({ at: "lobby" });
      })
      .catch((error: unknown) => {
        if (!current) return;
        const refused = error instanceof CallError ? error : new CallError("Something went wrong. Try again.", 0);
        setPhase({ at: "closed", why: refused.message, signIn: refused.status === 401 });
      });
    return () => {
      current = false;
    };
  }, [room]);

  const join = async (choice: LobbyChoice) => {
    if (!opened) return;
    let call = opened;
    if (call.room === NEW || !call.invite) {
      // The address names the room as soon as it exists, so a reload asks for its link instead of starting another.
      call = { ...call, ...await callToJoin(call, (room, invite) => {
        openHere(room, invite);
        setOpened({ ...opened, room, invite });
      }) };
    }
    const joined = await callDoors.join(call.room, !!call.me, {
      invite: call.invite, name: choice.name, transcribe: choice.transcribe, seat: seats.of(call.room),
    });
    seats.keep(call.room, joined.seat);
    chosen.current = choice;
    setPhase({ at: "in", joined, devices: choice.devices });
  };

  /** Back into the same call with the same choices and a new token. */
  const joinAgain = async (why: Left) => {
    const choice = chosen.current;
    if (!choice) return window.location.reload();
    setPhase({ at: "opening" });
    try {
      await join(choice);
    } catch (error) {
      const refused = error instanceof CallError ? error : new CallError("Something went wrong. Try again.", 0);
      // A call that has ended, or a sign-in that has run out, cannot be joined again from here; anything else can.
      if (refused.status === 404 || refused.status === 401) {
        setPhase({ at: "closed", why: refused.message, signIn: refused.status === 401 });
      } else {
        setPhase({ at: "left", why, note: refused.message });
      }
    }
  };
  const onChoice = useCallback((transcribe: boolean) => {
    if (chosen.current) chosen.current = { ...chosen.current, transcribe };
  }, []);

  const onLeft = useCallback((why: Left) => setPhase({ at: "left", why }), []);
  const onInvite = (invite: string) => {
    if (!opened) return;
    openHere(opened.room, invite);
    setOpened({ ...opened, invite });
  };

  if (phase.at === "in" && opened) {
    return (
      <CallRoom joined={phase.joined} devices={phase.devices} invite={opened.invite} onInvite={onInvite} onLeft={onLeft} onChoice={onChoice} />
    );
  }
  return (
    <main className="min-h-dvh bg-background flex flex-col items-center justify-center gap-6 p-4">
      <div className="flex items-center gap-2">
        <Logo size="md" showText={false} />
        <span className="font-semibold">Vexa call</span>
      </div>
      {phase.at === "opening" && <p role="status" className="text-sm text-muted-foreground">Opening the call…</p>}
      {phase.at === "lobby" && opened && (
        <Lobby starting={opened.room === NEW} notice={opened.notice} name={opened.me?.name ?? ""} onJoin={join} />
      )}
      {phase.at === "closed" && (
        <div className="text-center space-y-4 max-w-sm">
          <p role="alert">{phase.why}</p>
          {phase.signIn && <Button asChild><Link href="/login">Sign in</Link></Button>}
        </div>
      )}
      {phase.at === "left" && (
        <div className="text-center space-y-4 max-w-sm">
          <p role="status">{phase.note ?? LEFT_WORDS[phase.why]}</p>
          <div className="flex justify-center gap-2">
            {phase.why !== "ended" && phase.why !== "removed" && (
              <Button onClick={() => void joinAgain(phase.why)}>Join again</Button>
            )}
            {opened?.me && <Button variant="outline" asChild><a href={withBasePath("/meetings")}>Meetings</a></Button>}
          </div>
        </div>
      )}
    </main>
  );
}
