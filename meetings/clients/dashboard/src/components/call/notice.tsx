import { Captions, CaptionsOff } from "lucide-react";
import { Switch } from "@/components/ui/switch";
import type { CallNotice } from "@/lib/call/doors";

/** What a person is told before they join, and their own choice about it. */
export function Notice({ notice, transcribe, onTranscribe }: {
  notice: CallNotice;
  transcribe: boolean;
  onTranscribe: (on: boolean) => void;
}) {
  if (!notice.transcribed) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <CaptionsOff className="size-4 shrink-0" /> This call is not transcribed.
      </p>
    );
  }
  return (
    <div className="rounded-lg border p-3 space-y-3 text-sm">
      <p className="flex gap-2">
        <Captions className="size-4 shrink-0 mt-0.5" />
        <span>
          <strong>This call is transcribed.</strong> What each person says is written down under their name, and the
          host keeps the text.
          {notice.shared_screen_transcribed && " The sound of a shared screen is written down too."}
        </span>
      </p>
      <label className="flex items-center justify-between gap-3">
        <span>{transcribe ? "My words are transcribed" : "My words are not transcribed"}</span>
        <Switch checked={transcribe} onCheckedChange={onTranscribe} aria-label="Transcribe my words" />
      </label>
    </div>
  );
}
