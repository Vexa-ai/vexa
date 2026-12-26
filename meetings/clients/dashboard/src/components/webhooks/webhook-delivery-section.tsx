// A meeting's webhook deliveries, on the meeting's page.
"use client";

import { useEffect } from "react";
import { Webhook, Loader2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useWebhookStore, type WebhookDeliveryAttempt } from "@/stores/webhook-store";
import { cn } from "@/lib/utils";

interface WebhookDeliverySectionProps {
  meetingId: string;
}

/** One row's key: each attempt of one event is a row of its own, and all of them carry the event's id. */
export function deliveryRowKey(attempt: WebhookDeliveryAttempt, index: number): string {
  return `${attempt.event_id ?? "none"}:${attempt.attempt}:${index}`;
}

export function WebhookDeliverySection({ meetingId }: WebhookDeliverySectionProps) {
  const { meetingDeliveries, isLoadingMeetingDeliveries, meetingDeliveriesUnavailable, fetchMeetingDeliveries } =
    useWebhookStore();

  useEffect(() => {
    fetchMeetingDeliveries(meetingId);
  }, [meetingId, fetchMeetingDeliveries]);

  // Nothing to show when the deliveries the route read hold none for this meeting. The route reads only the
  // account's newest 100, so an older meeting of a busy account shows nothing as well.
  if (!isLoadingMeetingDeliveries && meetingDeliveries.length === 0 && !meetingDeliveriesUnavailable) {
    return null;
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Webhook className="h-4 w-4" />
          Webhook Delivery
        </CardTitle>
      </CardHeader>
      <CardContent>
        {isLoadingMeetingDeliveries ? (
          <div className="flex items-center justify-center py-4">
            <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
          </div>
        ) : meetingDeliveriesUnavailable ? (
          <p className="text-sm text-muted-foreground">
            The delivery history cannot be read right now, so this meeting&apos;s deliveries are not shown.
          </p>
        ) : (
          <div className="rounded-lg bg-muted/50 divide-y divide-border/50 overflow-hidden">
            {meetingDeliveries.map((attempt, index) => (
              <div
                key={deliveryRowKey(attempt, index)}
                className="px-4 py-3 flex items-center justify-between"
              >
                <div className="flex items-center gap-3">
                  <span
                    className={cn(
                      "w-2 h-2 rounded-full",
                      attempt.success
                        ? "bg-emerald-400"
                        : attempt.response_status !== null
                          ? "bg-red-400"
                          : "bg-muted-foreground/50"
                    )}
                  />
                  <div>
                    <p className="text-sm">
                      {attempt.event && <span className="font-mono">{attempt.event} · </span>}
                      Attempt {attempt.attempt}{" "}
                      <span className="text-muted-foreground">
                        {new Date(attempt.timestamp).toLocaleString("en-US", {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                          minute: "2-digit",
                          second: "2-digit",
                          hour12: false,
                        })}
                      </span>
                    </p>
                    <p className="text-[11px] font-mono text-muted-foreground mt-0.5">
                      POST {attempt.endpoint_url}
                    </p>
                  </div>
                </div>
                <div className="text-right">
                  <span
                    className={cn(
                      "inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium",
                      attempt.success
                        ? "bg-emerald-900/30 text-emerald-300"
                        : attempt.response_status !== null
                          ? "bg-red-900/30 text-red-300"
                          : "bg-muted text-muted-foreground"
                    )}
                  >
                    {attempt.response_status ?? attempt.outcome ?? "no answer"}
                  </span>
                  {typeof attempt.response_time_ms === "number" && (
                    <p className="text-[11px] text-muted-foreground mt-0.5">
                      {attempt.response_time_ms >= 1000
                        ? `${(attempt.response_time_ms / 1000).toFixed(1)}s`
                        : `${attempt.response_time_ms}ms`}
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
