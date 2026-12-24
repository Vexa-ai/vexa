// The window with a live browser in which a person signs a bot account in.
"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  closeSignIn,
  isFinal,
  liveViewSrc,
  PLATFORM_NAMES,
  readSignIn,
  type SignInSession,
  type SignInStatus,
} from "@/lib/bot-accounts";

const POLL_MS = 2000;
const LINE: Record<SignInStatus, string> = {
  starting: "Starting a secure browser…",
  ready: "Sign in below.",
  saved: "Signed in — saved as a bot account",
  failed: "Sign-in did not complete.",
  closed: "This browser session has ended.",
};

/** The browser itself while the person can sign in, else one line about where the sign-in stands. */
export function LiveView({ session, status }: { session: SignInSession; status: SignInStatus }) {
  if (status !== "ready") {
    return <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">{LINE[status]}</div>;
  }
  return (
    <iframe
      title={`${PLATFORM_NAMES[session.platform]} sign-in browser`}
      src={liveViewSrc(session)}
      className="w-full flex-1 border-0"
    />
  );
}

interface SignInWindowProps {
  session: SignInSession;
  onSaved: () => void;
  onClose: () => void;
}

/** A window with a live browser, open until the person closes it. Closing it early saves nothing. */
export function SignInWindow({ session, onSaved, onClose }: SignInWindowProps) {
  const [{ status, detail }, setProgress] = useState<{ status: SignInStatus; detail: string }>({
    status: "starting",
    detail: "",
  });
  const final = isFinal(status);

  useEffect(() => {
    if (final) return;
    let stopped = false;
    const poll = async () => {
      const next = await readSignIn(session.id);
      if (!stopped && next) setProgress(next);
    };
    void poll();
    const timer = setInterval(() => void poll(), POLL_MS);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [session.id, final]);

  useEffect(() => {
    if (status === "saved") onSaved();
  }, [status, onSaved]);

  const close = () => {
    if (!final) void closeSignIn(session.id);
    onClose();
  };
  // Only the button closes it: a stray click or Escape would lose a half-done sign-in.
  const stay = (event: Event) => event.preventDefault();

  return (
    <Dialog open>
      <DialogContent
        showCloseButton={false}
        onInteractOutside={stay}
        onEscapeKeyDown={stay}
        className="flex h-[min(820px,92vh)] w-[min(1100px,94vw)] flex-col gap-0 overflow-hidden p-0 sm:max-w-none"
      >
        <div className="flex items-center gap-3 border-b px-4 py-3">
          <DialogTitle>Sign in to {PLATFORM_NAMES[session.platform]}</DialogTitle>
          <DialogDescription role="status" className="min-w-0 flex-1">
            {LINE[status]}
            {status === "failed" && detail ? ` ${detail}` : ""}
          </DialogDescription>
          <Button variant="outline" onClick={close}>{final ? "Done" : "Close"}</Button>
        </div>
        <LiveView session={session} status={status} />
      </DialogContent>
    </Dialog>
  );
}
