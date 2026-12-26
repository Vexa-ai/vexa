"use client";

import { CaptionsOff, MicOff, MonitorUp } from "lucide-react";
import { staged, type CallPerson } from "@/lib/call/people";
import { cn } from "@/lib/utils";
import { Picture } from "./track";

/** Everyone in the call. A shared screen takes the stage and people line up beside it; without one they fill it. */
export function Stage({ people, lastSpeaker }: { people: CallPerson[]; lastSpeaker: string | null }) {
  const { sharing, tiles } = staged(people, lastSpeaker);
  if (sharing?.screen) {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-2 md:flex-row">
        <section className="relative min-h-0 flex-1 overflow-hidden rounded-xl bg-black">
          <Picture track={sharing.screen} whole />
          <Label><MonitorUp className="size-3.5" /> {sharing.self ? "You are sharing your screen" : `${sharing.name} shares a screen`}</Label>
        </section>
        <div className="flex shrink-0 gap-2 overflow-auto md:w-52 md:flex-col">
          {tiles.map((person) => <Tile key={person.id} person={person} className="aspect-video h-24 shrink-0 md:h-auto" />)}
        </div>
      </div>
    );
  }
  return (
    <div className={cn("grid min-h-0 flex-1 auto-rows-fr gap-2 overflow-auto", columns(tiles.length))}>
      {tiles.map((person) => <Tile key={person.id} person={person} className="min-h-32" />)}
    </div>
  );
}

function columns(count: number): string {
  if (count <= 1) return "grid-cols-1";
  if (count === 2) return "grid-cols-1 md:grid-cols-2";
  if (count <= 4) return "grid-cols-2";
  return count <= 9 ? "grid-cols-2 md:grid-cols-3" : "grid-cols-3 md:grid-cols-4";
}

function Tile({ person, className }: { person: CallPerson; className?: string }) {
  return (
    <figure className={cn("relative overflow-hidden rounded-xl bg-muted ring-2 ring-transparent", person.speaking && "ring-primary", className)}>
      {person.camera ? (
        <Picture track={person.camera} mirrored={person.self} />
      ) : (
        <div className="flex size-full items-center justify-center">
          <span className="flex size-16 items-center justify-center rounded-full bg-background text-xl font-medium">{initials(person.name)}</span>
        </div>
      )}
      <Label as="figcaption">
        {!person.microphone && <MicOff className="size-3.5" aria-label="Microphone off" />}
        <span className="truncate">{person.self ? `${person.name} (you)` : person.name}</span>
        {person.self && !person.transcribed && <CaptionsOff className="size-3.5" aria-label="Not transcribed" />}
      </Label>
    </figure>
  );
}

function Label({ as: Element = "p", children }: { as?: "p" | "figcaption"; children: React.ReactNode }) {
  return (
    <Element className="absolute bottom-2 left-2 flex max-w-[calc(100%-1rem)] items-center gap-1.5 rounded-md bg-black/60 px-2 py-1 text-xs text-white">
      {children}
    </Element>
  );
}

function initials(name: string): string {
  return name.replace(/\(guest\)$/, "").trim().split(/\s+/).slice(0, 2).map((word) => [...word][0]?.toUpperCase()).join("");
}
