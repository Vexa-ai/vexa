import { Monitor, Users, Video } from "lucide-react";
import { PLATFORM_CONFIG } from "@/types/vexa";
import { cn } from "@/lib/utils";

const COLORS: Record<string, string> = {
  google_meet: "text-emerald-500",
  teams: "text-violet-500",
  zoom: "text-blue-500",
  jitsi: "text-blue-500",
  nextcloud_talk: "text-blue-500",
  discord: "text-indigo-500",
  vexa_call: "text-emerald-500",
};
const SHAPES: Record<string, typeof Video> = { teams: Users, browser_session: Monitor };

/** The icon of a meeting's platform, with the platform's name for a reader and as a tooltip. */
export function PlatformIcon({ platform, className }: { platform: string; className?: string }) {
  const Icon = SHAPES[platform] ?? Video;
  const name = (PLATFORM_CONFIG as Record<string, { name: string } | undefined>)[platform]?.name ?? platform;
  return (
    <Icon role="img" aria-label={name} className={cn("h-5 w-5", COLORS[platform] ?? "text-muted-foreground", className)}>
      <title>{name}</title>
    </Icon>
  );
}
