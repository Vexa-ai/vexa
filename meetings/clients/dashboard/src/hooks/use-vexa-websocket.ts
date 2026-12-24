// For the join page: keeps the WebSocket to the gateway open and puts what it says into the live store.
"use client";

import { useEffect, useRef, useCallback } from "react";
import type {
  Platform,
  WebSocketIncomingMessage,
  TranscriptSegment,
  MeetingStatus,
} from "@/types/vexa";
import { useLiveStore } from "@/stores/live-store";
import { vexaAPI } from "@/lib/api";
import { withBasePath } from "@/lib/base-path";
import { openLiveSocket } from "@/lib/live-socket";

interface UseVexaWebSocketOptions {
  platform: Platform;
  nativeId: string;
  onTranscript?: (segment: TranscriptSegment) => void;
  onStatusChange?: (status: MeetingStatus) => void;
  onError?: (error: string) => void;
  autoConnect?: boolean;
}

interface UseVexaWebSocketReturn {
  isConnecting: boolean;
  isConnected: boolean;
  error: string | null;
  connect: () => void;
  disconnect: () => void;
}

interface SpeakerTranscriptSegment {
  segment_id?: string;
  absolute_start_time?: number | string;
  absolute_end_time?: number | string;
  start?: number;
  start_time?: number;
  end?: number;
  end_time?: number;
  text?: string;
  speaker?: string;
  language?: string;
  completed?: boolean;
  session_uid?: string;
  updated_at?: string;
}

type SpeakerTranscriptMessage = WebSocketIncomingMessage & {
  speaker?: string;
  confirmed?: SpeakerTranscriptSegment[];
  pending?: SpeakerTranscriptSegment[];
};

const PING_INTERVAL = 25000; // 25 seconds
const RECONNECT_BASE_MS = 3000;
const RECONNECT_MAX_MS = 60000;

/** How long to wait before connecting again after the socket closed, or null not to: a normal close, and the
 *  gateway's refusal of the key (4401) or of a key whose scopes read no meeting status (4403), which a retry
 *  cannot change. The wait doubles
 *  with each attempt, up to a minute, and is spread at random so many pages do not return at once. */
export function reconnectDelay(code: number, attempt: number, random: () => number = Math.random): number | null {
  if (code === 1000 || code === 4401 || code === 4403) return null;
  const ceiling = Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** attempt);
  return Math.round(ceiling / 2 + random() * (ceiling / 2));
}

/** Where the socket connects and with whose key, read at each connect from the runtime config, which takes
 *  the key from the sign-in cookie: the person signed in now, never an earlier one. */
export async function socketAddress(): Promise<{ wsUrl: string; authToken: string | null }> {
  try {
    const response = await fetch(withBasePath("/api/config"));
    const config = await response.json();
    return { wsUrl: config.wsUrl, authToken: config.authToken || null };
  } catch {
    console.error("[WS] Failed to fetch config for WebSocket URL");
    if (typeof window === "undefined") {
      throw new Error("WebSocket config is unavailable outside the browser");
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host;
    return {
      wsUrl: `${proto}//${host}/ws`,
      authToken: null
    };
  }
}

export function useVexaWebSocket(
  options: UseVexaWebSocketOptions
): UseVexaWebSocketReturn {
  const { platform, nativeId, onTranscript, onStatusChange, onError, autoConnect = true } = options;

  const wsRef = useRef<WebSocket | null>(null);
  const pingIntervalRef = useRef<NodeJS.Timeout | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const shouldReconnectRef = useRef(true);
  const reconnectAttemptRef = useRef(0);

  const {
    isConnecting,
    isConnected,
    connectionError,
    setConnectionState,
    addLiveTranscript,
    bootstrapLiveTranscripts,
    setBotStatus,
  } = useLiveStore();

  const bootstrappedRef = useRef(false);

  const cleanup = useCallback(() => {
    if (pingIntervalRef.current) {
      clearInterval(pingIntervalRef.current);
      pingIntervalRef.current = null;
    }
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
  }, []);

  const handleMessage = useCallback(
    (event: MessageEvent) => {
      try {
        const message: WebSocketIncomingMessage = JSON.parse(event.data);

        switch (message.type) {
          case "transcript": {
            // New format: per-speaker bundle with confirmed + pending arrays
            const transcriptMessage = message as SpeakerTranscriptMessage;
            const speaker = transcriptMessage.speaker || "";
            const allSegs = [
              ...(transcriptMessage.confirmed || []),
              ...(transcriptMessage.pending || []),
            ];
            for (const seg of allSegs) {
              if (!seg.text?.trim()) continue;
              const segmentId = seg.segment_id ?? seg.absolute_start_time;
              if (segmentId == null) continue;
              const absoluteStart = String(seg.absolute_start_time ?? segmentId);
              const absoluteEnd = String(seg.absolute_end_time ?? absoluteStart);
              const segment: TranscriptSegment = {
                id: String(segmentId),
                meeting_id: nativeId,
                start_time: seg.start || seg.start_time || 0,
                end_time: seg.end || seg.end_time || 0,
                absolute_start_time: absoluteStart,
                absolute_end_time: absoluteEnd,
                text: seg.text,
                speaker: seg.speaker || speaker,
                language: seg.language || "en",
                completed: seg.completed ?? false,
                session_uid: seg.session_uid || "",
                created_at: absoluteStart,
                updated_at: seg.updated_at,
                segment_id: seg.segment_id,
              };
              addLiveTranscript(segment);
              onTranscript?.(segment);
            }
            break;
          }
          case "transcript.mutable":
            // Legacy format: segments array in payload
            if (message.payload?.segments) {
              for (const seg of message.payload.segments) {
                if (!seg.text?.trim() || !seg.absolute_start_time) continue;
                const segment: TranscriptSegment = {
                  id: seg.segment_id || seg.absolute_start_time,
                  meeting_id: nativeId,
                  start_time: seg.start || 0,
                  end_time: seg.end_time || 0,
                  absolute_start_time: seg.absolute_start_time,
                  absolute_end_time: seg.absolute_end_time,
                  text: seg.text,
                  speaker: seg.speaker || "",
                  language: seg.language || "en",
                  completed: seg.completed,
                  session_uid: seg.session_uid || "",
                  created_at: seg.absolute_start_time,
                  updated_at: seg.updated_at,
                  segment_id: seg.segment_id,
                };
                addLiveTranscript(segment);
                onTranscript?.(segment);
              }
            }
            break;

          case "meeting.status":
            // Status is now in payload
            const status = message.payload?.status;
            if (status) {
              setBotStatus(status);
              onStatusChange?.(status);
            }
            break;

          case "subscribed":
            console.log("WebSocket: Subscribed to meeting", message.meetings);
            break;

          case "pong":
            // Keepalive acknowledged
            break;

          case "error": {
            const errMsg = message.error + (message.details ? `: ${message.details}` : "");
            console.error("WebSocket error:", errMsg);
            onError?.(errMsg);
            break;
          }
        }
      } catch (error) {
        console.error("Failed to parse WebSocket message:", error);
      }
    },
    [nativeId, addLiveTranscript, setBotStatus, onTranscript, onStatusChange, onError]
  );

  // Bootstrap transcripts from REST API before connecting
  const bootstrapFromRest = useCallback(async () => {
    if (bootstrappedRef.current) return;

    try {
      console.log(`[VexaWebSocket] Bootstrapping transcripts from REST API: ${platform}/${nativeId}`);
      const segments = await vexaAPI.getTranscripts(platform, nativeId);
      console.log(`[VexaWebSocket] Bootstrapped ${segments.length} segments from REST API`);
      
      // Bootstrap the live transcripts store
      bootstrapLiveTranscripts(segments);
      bootstrappedRef.current = true;
    } catch (error) {
      console.error("[VexaWebSocket] Bootstrap from REST API failed:", error);
      // Continue anyway - WebSocket will provide segments
      bootstrappedRef.current = true;
    }
  }, [platform, nativeId, bootstrapLiveTranscripts]);

  const connect = useCallback(async () => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      return;
    }

    cleanup();
    shouldReconnectRef.current = true;
    setConnectionState(true, false);

    // Bootstrap transcripts from REST API before connecting
    await bootstrapFromRest();

    const { wsUrl, authToken } = await socketAddress();
    console.log("WebSocket: Connecting to", wsUrl);

    try {
      const ws = openLiveSocket(wsUrl, authToken);
      wsRef.current = ws;

      ws.onopen = () => {
        console.log("WebSocket: Connected");
        reconnectAttemptRef.current = 0;
        setConnectionState(false, true);

        // Subscribe to meeting
        ws.send(
          JSON.stringify({
            action: "subscribe",
            meetings: [{ platform, native_id: nativeId }],
          })
        );

        // Start ping interval
        pingIntervalRef.current = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: "ping" }));
          }
        }, PING_INTERVAL);
      };

      ws.onmessage = handleMessage;

      ws.onerror = (event) => {
        console.error("WebSocket error:", event);
        setConnectionState(false, false, "Connection error");
        onError?.("WebSocket connection error");
      };

      ws.onclose = (event) => {
        console.log("WebSocket: Closed", event.code, event.reason);
        setConnectionState(false, false);

        // Cleanup ping interval
        if (pingIntervalRef.current) {
          clearInterval(pingIntervalRef.current);
          pingIntervalRef.current = null;
        }

        const delay = shouldReconnectRef.current ? reconnectDelay(event.code, reconnectAttemptRef.current) : null;
        if (delay !== null) {
          reconnectAttemptRef.current += 1;
          reconnectTimeoutRef.current = setTimeout(() => {
            console.log("WebSocket: Attempting reconnection...");
            connect();
          }, delay);
        } else if (event.code === 4401 || event.code === 4403) {
          setConnectionState(false, false, event.reason || "The live view was refused");
        }
      };
    } catch (error) {
      console.error("Failed to create WebSocket:", error);
      setConnectionState(false, false, (error as Error).message);
      onError?.((error as Error).message);
    }
  }, [platform, nativeId, handleMessage, cleanup, setConnectionState, onError, bootstrapFromRest]);

  const disconnect = useCallback(() => {
    shouldReconnectRef.current = false;
    cleanup();
    setConnectionState(false, false);
    bootstrappedRef.current = false; // Reset bootstrap flag on disconnect
  }, [cleanup, setConnectionState]);

  // Auto-connect on mount if enabled
  useEffect(() => {
    if (autoConnect && platform && nativeId) {
      connect();
    }

    return () => {
      shouldReconnectRef.current = false;
      cleanup();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoConnect, platform, nativeId]);

  return {
    isConnecting,
    isConnected,
    error: connectionError,
    connect,
    disconnect,
  };
}
