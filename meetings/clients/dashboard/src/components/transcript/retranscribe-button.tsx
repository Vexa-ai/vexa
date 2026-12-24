// The button that transcribes a finished meeting's recording, for the first time or again.
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Check, Loader2, RefreshCw, Undo2 } from "lucide-react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { LanguagePicker } from "@/components/language-picker";
import { vexaAPI } from "@/lib/api";
import { transcriptionFailure, transcriptionRun, type TranscriptionRun } from "@/lib/transcription-run";
import type { Meeting } from "@/types/vexa";

const POLL_MS = 5000;

interface RetranscribeButtonProps {
  meeting: Meeting;
  /** There is a text that a run would replace. */
  hasText: boolean;
  onDone?: () => void;
}

export function RetranscribeButton({ meeting, hasText, onDone }: RetranscribeButtonProps) {
  const [language, setLanguage] = useState("auto");
  const [run, setRun] = useState<TranscriptionRun | null>(() => transcriptionRun(meeting.data));
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = requesting || run?.state === "running";

  const onDoneRef = useRef(onDone);
  useEffect(() => {
    onDoneRef.current = onDone;
  }, [onDone]);

  // The record on the meeting decides, not the request: a proxy may drop a long request while the
  // server goes on, and a reloaded page has no request at all.
  const refresh = useCallback(async () => {
    const latest = transcriptionRun((await vexaAPI.getMeeting(meeting.id)).data);
    setRun(latest);
    return latest;
  }, [meeting.id]);

  useEffect(() => {
    if (run?.state !== "running") return;
    const timer = window.setInterval(async () => {
      try {
        if ((await refresh())?.state === "done") onDoneRef.current?.();
      } catch {
        // The next poll asks again.
      }
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [run?.state, refresh]);

  const start = async (request: () => Promise<unknown>) => {
    const before = run?.id;
    setError(null);
    setRequesting(true);
    try {
      await request();
      await refresh().catch(() => null);
      onDoneRef.current?.();
    } catch (e) {
      const latest = await refresh().catch(() => null);
      if (!latest || latest.id === before) setError((e as Error).message);
      else if (latest.state === "done") onDoneRef.current?.();
    } finally {
      setRequesting(false);
    }
  };

  const transcribe = () =>
    vexaAPI.transcribeMeeting(meeting.id, language === "auto" ? undefined : language, hasText);
  const restore = () => vexaAPI.restoreTranscript(meeting.id);

  const failure = error ?? (run?.state === "failed" ? transcriptionFailure(run) : null);

  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
      {running ? (
        <span className="flex items-center gap-1.5">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          {hasText ? "Replacing the transcript..." : "Transcribing the recording..."}
        </span>
      ) : (
        <>
          {failure ? (
            <span className="flex items-center gap-1.5 text-destructive">
              <AlertCircle className="h-3.5 w-3.5" />
              {failure}{hasText && " The transcript was not changed."}
            </span>
          ) : run?.state === "done" ? (
            <span className="flex items-center gap-1.5">
              <Check className="h-3.5 w-3.5" />
              {run.restored ? "Previous text put back" : "Transcribed from the recording"}
            </span>
          ) : null}
          {run?.previous && (
            <Button
              variant="outline"
              size="sm"
              className="h-7 lg:h-8 gap-1.5 text-xs lg:text-sm"
              onClick={() => start(restore)}
            >
              <Undo2 className="h-3.5 w-3.5" />
              Put previous text back
            </Button>
          )}
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="outline" size="sm" className="h-7 lg:h-8 gap-1.5 text-xs lg:text-sm">
                <RefreshCw className="h-3.5 w-3.5" />
                {hasText ? "Transcribe again" : "Transcribe the recording"}
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{hasText ? "Transcribe the recording again?" : "Transcribe the recording?"}</AlertDialogTitle>
                <AlertDialogDescription>
                  {hasText
                    ? "The present text will be replaced once the new one is complete. It is then kept as the previous version, and you can put it back. Only one version is kept: a version from an earlier run is deleted. Speaker names are carried over where the times match; other lines have no name."
                    : "This meeting has a recording and no text. The lines will have no speaker names."}{" "}
                  A run that takes longer than 10.5 minutes stops and changes nothing.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <LanguagePicker value={language} onValueChange={setLanguage} />
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction onClick={() => start(transcribe)}>
                  {hasText ? "Replace the transcript" : "Transcribe"}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </>
      )}
    </div>
  );
}
