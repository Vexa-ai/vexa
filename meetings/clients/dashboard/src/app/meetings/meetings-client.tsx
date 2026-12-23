"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { Plus, RefreshCw, CreditCard, Video, Loader2, Search, Monitor } from "lucide-react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { format, formatDistanceToNow } from "date-fns";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ErrorState } from "@/components/ui/error-state";
import { useMeetingsStore } from "@/stores/meetings-store";
import { useJoinModalStore } from "@/stores/join-modal-store";
import type { Platform, MeetingStatus, Meeting } from "@/types/vexa";
import { getDetailedStatus } from "@/types/vexa";
import { DocsLink } from "@/components/docs/docs-link";
import { getWebappUrl } from "@/lib/docs/webapp-url";
import { Input } from "@/components/ui/input";
import { cn, parseUTCTimestamp } from "@/lib/utils";
import { usePendingMeeting } from "@/hooks/use-pending-meeting";
import { toast } from "sonner";
import { withBasePath } from "@/lib/base-path";
import type { InitialMeetingsPage } from "@/lib/meeting-list";

function PlatformIcon({ platform }: { platform: string }) {
  if (platform === "google_meet") {
    return <Image src="/icons/icons8-google-meet-96.png" alt="Google Meet" width={20} height={20} className="rounded" />;
  }
  if (platform === "teams") {
    return <Image src="/icons/icons8-teams-96.png" alt="Teams" width={20} height={20} className="rounded" />;
  }
  if (platform === "browser_session") {
    return <Monitor className="h-5 w-5 text-muted-foreground" />;
  }
  if (platform === "jitsi") {
    return <Video className="h-5 w-5 text-blue-500" aria-label="Jitsi Meet" />;
  }
  if (platform === "zoom") {
    return <Image src="/icons/icons8-zoom-96.png" alt="Zoom" width={20} height={20} className="rounded" />;
  }
  if (platform === "nextcloud_talk") {
    return <Video className="h-5 w-5 text-blue-500" aria-label="Nextcloud Talk" />;
  }
  if (platform === "discord") {
    return <Video className="h-5 w-5 text-indigo-500" aria-label="Discord" />;
  }
  if (platform === "telemost") {
    return <Video className="h-5 w-5 text-blue-500" aria-label="Yandex Telemost" />;
  }
  return <Video className="h-5 w-5 text-muted-foreground" aria-label="Recording" />;
}

function StatusDot({ status }: { status: string }) {
  return (
    <span
      className={cn(
        "inline-block w-2 h-2 rounded-full",
        status === "completed" && "bg-emerald-400",
        status === "active" && "bg-emerald-400 animate-pulse",
        status === "joining" && "bg-blue-400",
        status === "awaiting_admission" && "bg-amber-400",
        status === "stopping" && "bg-amber-400",
        status === "failed" && "bg-red-400",
        status === "requested" && "bg-blue-400"
      )}
    />
  );
}

function formatDuration(startTime: string | null, endTime: string | null): string {
  if (!startTime || !endTime) return "—";
  const minutes = Math.round(
    (new Date(endTime).getTime() - new Date(startTime).getTime()) / 60000
  );
  if (minutes < 1) return "<1m";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`;
}

// v0.10.5.3 Pack D-1 (#265): parseUTCTimestamp interprets the unsuffixed-ISO
// API timestamp as UTC. date-fns format() then renders in browser-local tz.
// Pre-fix: new Date(dateStr) with unsuffixed-ISO was treated as local time,
// producing a tz-shifted display.
function formatDate(dateStr: string): string {
  const d = parseUTCTimestamp(dateStr);
  return format(d, "MMM d, HH:mm");
}

interface MeetingsClientProps {
  initialPage: InitialMeetingsPage;
}

export default function MeetingsClient({ initialPage }: MeetingsClientProps) {
  usePendingMeeting();
  const router = useRouter();
  const {
    meetings,
    isLoadingMeetings,
    isLoadingMore,
    hasMore,
    fetchMeetings,
    fetchMoreMeetings,
    hydrateMeetings,
    error,
    subscriptionRequired,
  } = useMeetingsStore();
  const openJoinModal = useJoinModalStore((state) => state.openModal);

  const [searchQuery, setSearchQuery] = useState("");
  const [platformFilter, setPlatformFilter] = useState<Platform | "all">("all");
  const [statusFilter, setStatusFilter] = useState<MeetingStatus | "all">("all");
  const [isCreatingBrowser, setIsCreatingBrowser] = useState(false);
  const [isUsingInitialPage, setIsUsingInitialPage] = useState(
    initialPage.state !== "fallback",
  );

  // Debounced server-side search
  const debounceRef = useRef<ReturnType<typeof setTimeout>>(null);
  const filtersRef = useRef({ search: "", status: "" as string, platform: "" as string });

  const applyFilters = useCallback((search: string, status: string, platform: string) => {
    filtersRef.current = { search, status, platform };
    fetchMeetings({
      search: search || undefined,
      status: status === "all" ? undefined : status,
      platform: platform === "all" ? undefined : platform,
      exclude_planned: true,
    });
  }, [fetchMeetings]);

  async function handleStartBrowserSession() {
    setIsCreatingBrowser(true);
    try {
      const body: Record<string, string> = { mode: "browser_session" };
      // Read git workspace config from localStorage
      try {
        const git = JSON.parse(localStorage.getItem("vexa-browser-git") || "{}");
        if (git.repo && git.token) {
          body.workspaceGitRepo = git.repo;
          body.workspaceGitToken = git.token;
          body.workspaceGitBranch = git.branch || "main";
        }
      } catch {}
      const response = await fetch(withBasePath("/api/vexa/bots"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        const err = await response.json().catch(() => ({ detail: "Failed" }));
        throw new Error(err.detail || "Failed to create session");
      }
      const meeting = await response.json();
      // Navigate to the session
      setTimeout(() => router.push(`/meetings/${meeting.id}`), 2000);
    } catch (error) {
      toast.error((error as Error).message);
      setIsCreatingBrowser(false);
    }
  }

  // Render the server-loaded first page immediately. Only a failed preload
  // uses the existing client request path.
  useEffect(() => {
    if (initialPage.state === "fallback") {
      applyFilters("", "all", "all");
      return;
    }
    hydrateMeetings(initialPage);
    setIsUsingInitialPage(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const initialFilterPass = useRef(true);
  useEffect(() => {
    if (initialFilterPass.current) {
      initialFilterPass.current = false;
      return;
    }
    setIsUsingInitialPage(false);
    applyFilters(searchQuery, statusFilter, platformFilter);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter, platformFilter]);

  // Debounce search input (300ms)
  const handleSearchChange = useCallback((value: string) => {
    setSearchQuery(value);
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      applyFilters(value, statusFilter, platformFilter);
    }, 300);
  }, [applyFilters, statusFilter, platformFilter]);

  const visibleMeetings = isUsingInitialPage ? initialPage.meetings : meetings;
  const visibleHasMore = isUsingInitialPage ? initialPage.hasMore : hasMore;
  const visibleSubscriptionRequired = isUsingInitialPage
    ? initialPage.state === "subscription_required"
    : subscriptionRequired;

  // Infinite scroll
  const sentinelRef = useRef<HTMLDivElement>(null);
  const handleLoadMore = useCallback(() => {
    if (hasMore && !isLoadingMore && !isLoadingMeetings) {
      fetchMoreMeetings();
    }
  }, [hasMore, isLoadingMore, isLoadingMeetings, fetchMoreMeetings]);

  useEffect(() => {
    const el = sentinelRef.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => { if (entry.isIntersecting) handleLoadMore(); },
      { rootMargin: "200px" }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [handleLoadMore]);

  const handleRefresh = () => applyFilters(searchQuery, statusFilter, platformFilter);

  const handleSubscribe = () => {
    window.open(`${getWebappUrl()}/pricing`, "_blank");
  };

  return (
    <div className="space-y-6">
      {visibleSubscriptionRequired && (
        <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950 p-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <CreditCard className="h-5 w-5 text-amber-600 dark:text-amber-400 flex-shrink-0" />
            <div>
              <p className="text-sm font-medium text-amber-800 dark:text-amber-200">Subscription required</p>
              <p className="text-xs text-amber-700 dark:text-amber-300">
                Subscribe to a plan to create new bots and access the API.
              </p>
            </div>
          </div>
          <Button onClick={handleSubscribe} size="sm" className="bg-amber-600 hover:bg-amber-700 text-white flex-shrink-0">
            View Plans
          </Button>
        </div>
      )}

      {/* Header */}
      <div className="sticky top-0 z-10 bg-background -mx-4 md:-mx-6 px-4 md:px-6 py-4 -mt-4 md:-mt-6 border-b border-border/50 space-y-4">
        {/* Top row: title + join button */}
        <div className="flex items-center justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-[-0.02em] text-foreground">Meetings</h1>
              <DocsLink href="/docs/rest/meetings#list-meetings" />
            </div>
            <p className="text-sm text-muted-foreground">
              Browse and search your meeting transcriptions
            </p>
          </div>
          <div className="flex items-center gap-2 flex-shrink-0">
            <Button variant="outline" size="icon" onClick={handleRefresh} disabled={isLoadingMeetings}>
              <RefreshCw className={`h-4 w-4 ${isLoadingMeetings ? "animate-spin" : ""}`} />
            </Button>
            {!visibleSubscriptionRequired && (
              <div className="flex items-center">
                <Button onClick={openJoinModal}>
                  <Plus className="mr-2 h-4 w-4" />
                  <span className="hidden sm:inline">Join Meeting</span>
                  <span className="sm:hidden">Join</span>
                </Button>
                <DocsLink href="/docs/rest/bots#create-bot" />
              </div>
            )}
          </div>
        </div>
        {/* Filters row */}
        <div className="flex flex-col sm:flex-row sm:flex-wrap gap-2">
          <div className="relative flex-1 min-w-0 sm:min-w-[180px] sm:max-w-[240px]">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder="Search meetings..."
              value={searchQuery}
              onChange={(e) => handleSearchChange(e.target.value)}
              className="w-full pl-8"
            />
          </div>
          <div className="flex gap-2 min-w-0">
            <Select value={platformFilter} onValueChange={(v) => setPlatformFilter(v as Platform | "all")}>
              <SelectTrigger className="flex-1 min-w-0 sm:w-[140px] lg:w-[150px]">
                <SelectValue placeholder="All Platforms" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Platforms</SelectItem>
                <SelectItem value="google_meet">Google Meet</SelectItem>
                <SelectItem value="teams">Teams</SelectItem>
                <SelectItem value="zoom">Zoom</SelectItem>
                <SelectItem value="browser_session">Browser</SelectItem>
              </SelectContent>
            </Select>
            <Select value={statusFilter} onValueChange={(v) => setStatusFilter(v as MeetingStatus | "all")}>
              <SelectTrigger className="flex-1 min-w-0 sm:w-[130px] lg:w-[150px]">
                <SelectValue placeholder="All Status" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Status</SelectItem>
                <SelectItem value="active">Active</SelectItem>
                <SelectItem value="completed">Completed</SelectItem>
                <SelectItem value="failed">Failed</SelectItem>
                <SelectItem value="joining">Joining</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
      </div>

      {/* Meetings table */}
      {error ? (
        <ErrorState error={error} onRetry={fetchMeetings} />
      ) : visibleSubscriptionRequired && visibleMeetings.length === 0 ? (
        <ErrorState
          type="subscription"
          title="Subscribe to continue"
          message="Your trial has ended. Subscribe to a plan to create bots and access meeting transcriptions."
          actionLabel="View Plans"
          onAction={handleSubscribe}
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b text-xs text-muted-foreground uppercase tracking-wider">
                  <th className="hidden sm:table-cell text-left px-5 py-3 font-medium">Platform</th>
                  <th className="text-left px-5 py-3 font-medium">Meeting</th>
                  <th className="text-left px-5 py-3 font-medium">Status</th>
                  <th className="text-left px-5 py-3 font-medium">Duration</th>
                  <th className="hidden lg:table-cell text-left px-5 py-3 font-medium">Participants</th>
                  <th className="hidden sm:table-cell text-left px-5 py-3 font-medium">Time</th>
                </tr>
              </thead>
              <tbody className="text-sm">
                {isLoadingMeetings ? (
                  <tr>
                    <td colSpan={6} className="px-5 py-12 text-center">
                      <Loader2 className="h-5 w-5 animate-spin mx-auto text-muted-foreground" />
                    </td>
                  </tr>
                ) : visibleMeetings.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-5 py-12 text-center">
                      <div className="flex flex-col items-center gap-2">
                        <Video className="h-8 w-8 text-muted-foreground/50" />
                        <p className="text-sm text-muted-foreground">
                          {searchQuery.trim() || platformFilter !== "all" || statusFilter !== "all"
                            ? "No meetings match your filters"
                            : "No meetings yet"}
                        </p>
                        {!searchQuery.trim() && platformFilter === "all" && statusFilter === "all" && !visibleSubscriptionRequired && (
                          <Button onClick={openJoinModal} size="sm" variant="outline" className="mt-2">
                            <Plus className="mr-2 h-3.5 w-3.5" />
                            Join your first meeting
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ) : (
                  visibleMeetings.map((meeting) => (
                    <MeetingRow key={meeting.id} meeting={meeting} />
                  ))
                )}
              </tbody>
            </table>
          </div>
          {(visibleHasMore || isLoadingMore) && (
            <div ref={sentinelRef} className="flex justify-center py-4">
              {isLoadingMore && <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />}
            </div>
          )}
        </Card>
      )}

    </div>
  );
}

function MeetingRow({ meeting }: { meeting: Meeting }) {
  const router = useRouter();
  const statusConfig = getDetailedStatus(meeting.status, meeting.data);
  const displayTitle = meeting.data?.name || meeting.data?.title || meeting.platform_specific_id;
  const participants = meeting.data?.participants || [];

  return (
      <tr
        className="border-b border-border/50 hover:bg-muted/30 cursor-pointer transition-colors"
        onClick={() => router.push(`/meetings/${meeting.id}`)}
      >
        <td className="hidden sm:table-cell px-5 py-3">
          <PlatformIcon platform={meeting.platform} />
        </td>
        <td className="px-5 py-3">
          <span className="font-medium">{displayTitle}</span>
          {(meeting.data?.name || meeting.data?.title) && (
            <span className="block text-xs text-muted-foreground font-mono mt-0.5">
              {meeting.platform_specific_id}
            </span>
          )}
        </td>
        <td className="px-5 py-3">
          <span className="inline-flex items-center gap-1.5">
            <StatusDot status={meeting.status} />
            <span
              className={cn(
                "text-xs",
                (meeting.status === "completed") && "text-emerald-400",
                (meeting.status === "active" || meeting.status === "joining") && "text-emerald-400",
                (meeting.status === "awaiting_admission" || meeting.status === "stopping") && "text-amber-400",
                meeting.status === "failed" && "text-red-400"
              )}
            >
              {statusConfig.label}
            </span>
          </span>
        </td>
        <td className="px-5 py-3 text-muted-foreground">
          {formatDuration(meeting.start_time, meeting.end_time)}
        </td>
        <td className="hidden lg:table-cell px-5 py-3 text-muted-foreground text-xs">
          {participants.length > 0 ? (
            <span>
              {participants.slice(0, 2).join(", ")}
              {participants.length > 2 && ` +${participants.length - 2}`}
            </span>
          ) : (
            "—"
          )}
        </td>
        <td className="hidden sm:table-cell px-5 py-3 text-muted-foreground text-xs whitespace-nowrap">
          {meeting.start_time ? (
            <>
              {formatDate(meeting.start_time)}
              <span className="block text-[10px] text-muted-foreground/70">
                {formatDistanceToNow(parseUTCTimestamp(meeting.start_time), { addSuffix: true })}
              </span>
            </>
          ) : meeting.created_at ? (
            formatDate(meeting.created_at)
          ) : (
            "—"
          )}
        </td>
      </tr>
  );
}
