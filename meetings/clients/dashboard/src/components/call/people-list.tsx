"use client";

import { useState } from "react";
import { Copy, RefreshCw, UserMinus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { callDoors, callLink } from "@/lib/call/doors";
import type { CallPerson } from "@/lib/call/people";

/** Who is in the call, and the link that brings others. The host can remove a person and make a new link. */
export function PeopleList({ room, people, invite, owner, onInvite }: {
  room: string;
  people: CallPerson[];
  invite: string;
  owner: boolean;
  onInvite: (invite: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const link = callLink(window.location.origin, room, invite);
  const act = async (step: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await step();
      toast.success(done);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Something went wrong. Try again.");
    }
    setBusy(false);
  };
  return (
    <div className="space-y-4 text-sm">
      <div className="space-y-2">
        <p className="font-medium">Send this link to invite people</p>
        <input readOnly value={link} aria-label="Link to this call" onFocus={(event) => event.target.select()}
          className="w-full rounded-md border bg-background px-2 py-1.5 text-xs" />
        <div className="flex gap-2">
          <Button size="sm" variant="secondary" onClick={() => act(() => navigator.clipboard.writeText(link), "Link copied")}>
            <Copy /> Copy
          </Button>
          {owner && (
            <Button size="sm" variant="ghost" disabled={busy}
              onClick={() => act(async () => onInvite(await callDoors.link(room, true)), "The old link no longer works")}>
              <RefreshCw /> New link
            </Button>
          )}
        </div>
      </div>
      <ul className="space-y-1">
        {people.map((person) => (
          <li key={person.id} className="flex items-center justify-between gap-2 py-1">
            <span className="min-w-0 truncate">
              {person.name}{person.self && " (you)"}
              {person.self && !person.transcribed && <span className="text-muted-foreground"> · not transcribed</span>}
            </span>
            {owner && !person.self && (
              <Button size="icon-sm" variant="ghost" disabled={busy} aria-label={`Remove ${person.name}`}
                onClick={() => act(() => callDoors.remove(room, person.id), `${person.name} was removed. Make a new link to keep them out.`)}>
                <UserMinus />
              </Button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
