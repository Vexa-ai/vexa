import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";

/** The page of a meeting whose owner deleted it: what is gone, and the way back to the list. */
export function MeetingDeleted() {
  return (
    <div className="mx-auto max-w-md space-y-4 py-16 text-center">
      <h1 className="text-xl font-semibold">This meeting was deleted</h1>
      <p className="text-sm text-muted-foreground">Its transcript and recording are gone.</p>
      <Button asChild variant="outline">
        <Link href="/meetings">
          <ArrowLeft className="mr-2 h-4 w-4" />
          Back to meetings
        </Link>
      </Button>
    </div>
  );
}
