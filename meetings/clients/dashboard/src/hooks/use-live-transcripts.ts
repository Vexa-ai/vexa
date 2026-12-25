// Keeps a meeting's text current: loads it once, then follows the WebSocket.
"use client";

import { useEffect, useRef, useCallback, useState } from "react";
import type {
  Platform,
  WebSocketIncomingMessage,
  MeetingStatus,
  TranscriptSegment,
  WebSocketSegment,
  ChatMessage,
} from "@/types/vexa";
import { useMeetingsStore } from "@/stores/meetings-store";
import { useAuthStore } from "@/stores/auth-store";
import { vexaAPI } from "@/lib/api";
import { withBasePath } from "@/lib/base-path";
import { openLiveSocket } from "@/lib/live-socket";

interface UseLiveTranscriptsOptions {
  platform: Platform;
  nativeId: string;
  meetingId: string;
  isActive: boolean;
  onStatusChange?: (status: MeetingStatus) => void;
}

interface UseLiveTranscriptsReturn {
  isConnecting: boolean;
  isConnected: boolean;
  connectionError: string | null;
  reconnectAttempts: number;
}

// Configuration
const PING_INTERVAL = 25000; // 25 seconds
const INITIAL_RECONNECT_DELAY = 1000; // 1 second
const MAX_RECONNECT_DELAY = 30000; // 30 seconds
// The gateway closes with these when the key may not follow the meeting; asking again cannot help.
const REFUSED_CLOSE_CODES = new Set([4401, 4403]);

/**
 * Hook for managing live transcript updates via WebSocket.
 * 1. Bootstrap from REST API (seed in-memory map by segment_id)
 * 2. Connect to WebSocket and subscribe to meeting
 * 3. Process "transcript" bundle messages (per-speaker confirmed + pending)
 * 4. Two-map model: _confirmed (by segment_id, append-only) + _pendingBySpeaker (replaced per tick)
 * 5. State management delegated to @vexaai/transcript-rendering (bootstrapConfirmed, applyTranscriptTick)
 */
export function useLiveTranscripts(
  options: UseLiveTranscriptsOptions
): UseLiveTranscriptsReturn {
  const { platform, nativeId, meetingId, isActive, onStatusChange } = options;

  // Connection state
  const [isConnecting, setIsConnecting] = useState(false);
  const [isConnected, setIsConnected] = useState(false);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [reconnectAttempts, setReconnectAttempts] = useState(0);

  // Refs for cleanup and internal state
  const wsRef = useRef<WebSocket | null>(null);
  const pingIntervalRef = useRef<NodeJS.Timeout | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const shouldReconnectRef = useRef(true);
  const mountedRef = useRef(true);
  const reconnectAttemptsRef = useRef(0);
  const bootstrappedRef = useRef(false);
  // The text on the page may lack lines: the first load failed, or the socket was closed for a while.
  const staleRef = useRef(false);
  // While the text is loaded again, what the socket brings waits here, to be applied on top of it.
  const heldRef = useRef<MessageEvent[] | null>(null);

  // Store refs for stable callbacks
  const onStatusChangeRef = useRef(onStatusChange);
  onStatusChangeRef.current = onStatusChange;

  // Auth token from store (client-side, more reliable than httpOnly cookie via /api/config)
  const storeToken = useAuthStore((state) => state.token);

  // Store actions (stable references from Zustand)
  const bootstrapTranscripts = useMeetingsStore((state) => state.bootstrapTranscripts);
  const upsertTranscriptSegments = useMeetingsStore((state) => state.upsertTranscriptSegments);
  const updateMeetingStatus = useMeetingsStore((state) => state.updateMeetingStatus);
  const addChatMessage = useMeetingsStore((state) => state.addChatMessage);

  // Convert WebSocket segment to TranscriptSegment format
  const convertWebSocketSegment = useCallback(
    (seg: WebSocketSegment): TranscriptSegment => ({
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
    }),
    [nativeId]
  );

  // Step 1: Bootstrap from REST API
  const bootstrapFromRest = useCallback(async () => {
    if (bootstrappedRef.current) return;

    try {
      console.log(`[LiveTranscripts] Bootstrapping from REST API: ${platform}/${nativeId}`);
      const segments = await vexaAPI.getTranscripts(platform, nativeId);
      console.log(`[LiveTranscripts] Bootstrapped ${segments.length} segments from REST API`);
      
      // Bootstrap the transcript map (algorithm step 1)
      bootstrapTranscripts(segments);
      bootstrappedRef.current = true;
    } catch (error) {
      console.error("[LiveTranscripts] Bootstrap from REST API failed:", error);
      // Continue anyway - WebSocket will provide segments, and the next connect loads it again
      bootstrappedRef.current = true;
      staleRef.current = true;
    }
  }, [platform, nativeId, bootstrapTranscripts]);

  // Load the whole text again, for the lines said while the socket was closed.
  const reloadFromRest = useCallback(async () => {
    try {
      bootstrapTranscripts(await vexaAPI.getTranscripts(platform, nativeId));
      staleRef.current = false;
    } catch (error) {
      console.error("[LiveTranscripts] Reload from REST API failed:", error);
    }
  }, [platform, nativeId, bootstrapTranscripts]);

  // Calculate reconnect delay with exponential backoff
  const getReconnectDelay = useCallback((attempt: number) => {
    const delay = Math.min(
      INITIAL_RECONNECT_DELAY * Math.pow(2, attempt),
      MAX_RECONNECT_DELAY
    );
    // Add jitter (±20%)
    const jitter = delay * 0.2 * (Math.random() - 0.5);
    return Math.round(delay + jitter);
  }, []);

  // Cleanup all intervals and connections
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
      wsRef.current.close(1000, "Cleanup");
      wsRef.current = null;
    }
  }, []);

  // WebSocket connection function
  const connect = useCallback(async () => {
    if (!mountedRef.current || !shouldReconnectRef.current) return;
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    // Clean up any existing connection
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    if (pingIntervalRef.current) {
      clearInterval(pingIntervalRef.current);
      pingIntervalRef.current = null;
    }

    setIsConnecting(true);
    setConnectionError(null);

    // Fetch WebSocket URL from runtime config API
    // Auth token comes from the client-side auth store (more reliable than httpOnly cookie)
    let wsUrl: string;
    try {
      const configResponse = await fetch(withBasePath("/api/config"));
      const config = await configResponse.json();
      wsUrl = config.wsUrl;
    } catch (error) {
      // Fallback to default (runtime config should always be available)
      console.error("[WS] Failed to fetch config for WebSocket URL:", error);
      wsUrl = `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}/ws`;
    }

    // Use auth token from the Zustand store, fall back to config endpoint token
    let authToken = storeToken;
    if (!authToken) {
      try {
        const configResp = await fetch(withBasePath("/api/config"));
        const configData = await configResp.json();
        authToken = configData.authToken || null;
      } catch {}
    }

    console.log("[LiveTranscripts] Connecting to:", wsUrl);

    try {
      const ws = openLiveSocket(wsUrl, authToken);
      wsRef.current = ws;

      ws.onopen = async () => {
        if (!mountedRef.current) return;

        console.log("[LiveTranscripts] Connected");
        setIsConnecting(false);
        setIsConnected(true);
        setReconnectAttempts(0);
        reconnectAttemptsRef.current = 0;
        setConnectionError(null);

        // Step 3: Subscribe to meeting for live transcript updates
        const subscribeMessage = {
          action: "subscribe",
          meetings: [{ platform, native_id: nativeId }],
        };
        ws.send(JSON.stringify(subscribeMessage));

        // Start ping interval for keepalive
        pingIntervalRef.current = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: "ping" }));
          }
        }, PING_INTERVAL);

        // Subscribed first, so nothing said during the load is missed; then the load, then what came meanwhile.
        if (staleRef.current) {
          heldRef.current = [];
          await reloadFromRest();
          const held = heldRef.current ?? [];
          heldRef.current = null;
          for (const event of held) handleMessage(event);
        }
      };

      ws.onmessage = (event) => {
        if (heldRef.current) {
          heldRef.current.push(event);
          return;
        }
        handleMessage(event);
      };

      function handleMessage(event: MessageEvent) {
        if (!mountedRef.current) return;

        try {
          const message: WebSocketIncomingMessage = JSON.parse(event.data);

          switch (message.type) {
            case "transcript": {
              // New format: per-speaker bundle with confirmed + pending
              const speaker = (message as any).speaker || "";
              const confirmedSegs = ((message as any).confirmed || [])
                .filter((s: any) => s.text?.trim())
                .map((s: any) => convertWebSocketSegment(s));
              const pendingSegs = ((message as any).pending || [])
                .filter((s: any) => s.text?.trim())
                .map((s: any) => convertWebSocketSegment(s));
              if (confirmedSegs.length > 0 || pendingSegs.length >= 0) {
                upsertTranscriptSegments(confirmedSegs, pendingSegs, speaker);
                console.log(
                  `[LiveTranscripts] transcript: ${confirmedSegs.length}C + ${pendingSegs.length}P for ${speaker}`
                );
              }
              break;
            }
            case "transcript.mutable":
            case "transcript.finalized": {
              // Legacy: collector no longer publishes these. Log and ignore.
              console.warn("[LiveTranscripts] Ignoring legacy message type:", message.type);
              break;
            }

            case "chat.new_message":
              // Real-time chat message from the bot
              if (message.payload) {
                addChatMessage(message.payload as ChatMessage);
                console.log(
                  `[LiveTranscripts] chat.new_message: ${(message.payload as ChatMessage).sender}`
                );
              }
              break;

            case "meeting.status":
              // Update meeting status in the store (status is in payload)
              const status = message.payload?.status;
              if (status) {
                updateMeetingStatus(meetingId, status);
                onStatusChangeRef.current?.(status);

                // If meeting ended, disconnect WebSocket
                if (status === "completed" || status === "failed") {
                  console.log("[LiveTranscripts] Meeting ended, disconnecting");
                  shouldReconnectRef.current = false;
                  ws.close(1000, "Meeting ended");
                }
              }
              break;

            case "subscribed":
              console.log("[LiveTranscripts] Successfully subscribed to meeting", message.meetings);
              break;

            case "pong":
              // Keepalive acknowledged - connection is healthy
              break;

            case "error": {
              const errMsg = message.error + (message.details ? `: ${message.details}` : "");
              console.error("[LiveTranscripts] Server error:", errMsg);
              setConnectionError(errMsg);
              break;
            }
          }
        } catch (error) {
          console.error("[LiveTranscripts] Failed to parse message:", error);
        }
      }

      ws.onerror = (event) => {
        // WebSocket onerror events are often empty - actual error details come from onclose
        // Only log if we have useful information, otherwise rely on onclose for details
        const errorInfo = {
          readyState: ws.readyState,
          url: ws.url,
          protocol: ws.protocol,
          extensions: ws.extensions,
          eventType: event.type,
        };
        
        // Check if there's actual error information
        const hasErrorDetails = (event as any).error || (event as any).message;
        
        if (hasErrorDetails) {
          console.error("[LiveTranscripts] WebSocket error:", {
            ...errorInfo,
            error: (event as any).error,
            message: (event as any).message,
          });
        } else {
          // Empty error event - just log state, actual error will be in onclose
          console.warn("[LiveTranscripts] WebSocket error event (details will be in onclose):", errorInfo);
        }

        if (!mountedRef.current) return;
        // Don't set connection error here - wait for onclose which has actual error codes
        // setConnectionError will be set in onclose with more details
      };

      ws.onclose = (event) => {
        if (!mountedRef.current) return;

        // onclose provides the actual error information (code and reason)
        const closeInfo = {
          code: event.code,
          reason: event.reason || 'No reason provided',
          wasClean: event.wasClean,
          readyState: ws.readyState,
        };

        // Log with appropriate level based on whether it was clean or not
        if (event.wasClean) {
          console.log("[LiveTranscripts] Disconnected cleanly:", closeInfo);
        } else {
          // Unclean close indicates an error - log as warning/error
          const errorMessage = event.reason || `Connection closed unexpectedly (code: ${event.code})`;
          console.warn("[LiveTranscripts] Connection closed with error:", closeInfo);
          setConnectionError(errorMessage);
        }

        setIsConnecting(false);
        setIsConnected(false);

        // Cleanup ping interval
        if (pingIntervalRef.current) {
          clearInterval(pingIntervalRef.current);
          pingIntervalRef.current = null;
        }

        staleRef.current = true;

        if (REFUSED_CLOSE_CODES.has(event.code)) {
          shouldReconnectRef.current = false;
          setConnectionError("This key may not follow the meeting live.");
          return;
        }

        // Auto-reconnect if not intentionally closed, for as long as the page is open
        if (shouldReconnectRef.current && event.code !== 1000) {
          reconnectAttemptsRef.current += 1;
          const attempts = reconnectAttemptsRef.current;
          setReconnectAttempts(attempts);

          const delay = getReconnectDelay(attempts);
          console.log(`[LiveTranscripts] Reconnecting in ${delay}ms (attempt ${attempts})`);

          reconnectTimeoutRef.current = setTimeout(() => {
            if (mountedRef.current && shouldReconnectRef.current) {
              connect();
            }
          }, delay);
        }
      };
    } catch (error) {
      console.error("[LiveTranscripts] Failed to create WebSocket:", error);
      if (!mountedRef.current) return;

      setIsConnecting(false);
      setConnectionError((error as Error).message);
    }
  }, [
    platform,
    nativeId,
    meetingId,
    storeToken,
    convertWebSocketSegment,
    upsertTranscriptSegments,
    updateMeetingStatus,
    addChatMessage,
    getReconnectDelay,
    reloadFromRest,
    cleanup,
  ]);

  // Main connection effect
  useEffect(() => {
    if (!isActive || !platform || !nativeId) {
      // Clean up and reset when not active
      shouldReconnectRef.current = false;
      cleanup();
      setIsConnecting(false);
      setIsConnected(false);
      setReconnectAttempts(0);
      reconnectAttemptsRef.current = 0;
      bootstrappedRef.current = false;
      staleRef.current = false;
      return;
    }

    mountedRef.current = true;
    shouldReconnectRef.current = true;
    reconnectAttemptsRef.current = 0;
    setReconnectAttempts(0);

    // Step 1: Bootstrap from REST API first
    bootstrapFromRest().then(() => {
      // Step 2: Connect to WebSocket after bootstrap
      connect();
    });

    // Cleanup on unmount or when dependencies change
    return () => {
      mountedRef.current = false;
      shouldReconnectRef.current = false;
      cleanup();
      setIsConnecting(false);
      setIsConnected(false);
    };
  }, [isActive, platform, nativeId, bootstrapFromRest, connect, cleanup]);

  return {
    isConnecting,
    isConnected,
    connectionError,
    reconnectAttempts,
  };
}
