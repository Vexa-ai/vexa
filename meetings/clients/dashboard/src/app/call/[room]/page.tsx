import type { Metadata } from "next";
import { CallPage } from "@/components/call/call-page";

export const metadata: Metadata = { title: "Call", robots: { index: false }, referrer: "no-referrer" };

/** `/call/new` starts a call; `/call/<room>#<secret>` opens one. */
export default async function Page({ params }: { params: Promise<{ room: string }> }) {
  return <CallPage room={(await params).room} />;
}
