// The webhook and its deliveries, for the pages.
import { create } from "zustand";
import { withBasePath } from "@/lib/base-path";

// ==========================================
// Webhook Types
// ==========================================

export type WebhookDeliveryStatus = "delivered" | "retrying" | "failed" | "suppressed";

export interface WebhookDelivery {
  id: string;
  event: string;
  meeting_id: string;
  meeting_name: string;
  status: WebhookDeliveryStatus;
  /** The named outcome from the core ledger (#817 taxonomy); absent on Test rows. */
  outcome?: string;
  /** "ledger" for real deliveries read from the core; "test" for the dashboard's Test button. */
  source?: "ledger" | "test";
  attempts: number;
  max_attempts: number;
  response_status: number | null;
  response_time_ms: number | null;
  endpoint_url: string;
  created_at: string;
  last_attempt_at: string;
}

export interface WebhookDeliveryAttempt {
  attempt: number;
  timestamp: string;
  endpoint_url: string;
  response_status: number | null;
  response_time_ms: number | null;
  success: boolean;
  /** The ledger's named outcome, such as delivered, blocked or queued. */
  outcome?: string;
  /** The event sent, such as meeting.completed, and the ledger's id of it. */
  event?: string;
  event_id?: string | null;
}

export interface WebhookStats {
  total: number;
  delivered: number;
  retrying: number;
  failed: number;
}

export interface WebhookConfig {
  endpoint_url: string;
  signing_secret_masked: string;
  events: Record<string, boolean>;
}

/** What the page saves. A secret goes only when the person typed one; otherwise the stored one stays. */
export interface WebhookSettings {
  endpoint_url: string;
  events: Record<string, boolean>;
  signing_secret?: string;
}

export function webhookSettings(endpointUrl: string, events: Record<string, boolean>, typedSecret: string): WebhookSettings {
  const secret = typedSecret.trim();
  return { endpoint_url: endpointUrl, events, ...(secret ? { signing_secret: secret } : {}) };
}

interface WebhookState {
  // Deliveries list
  deliveries: WebhookDelivery[];
  stats: WebhookStats;
  isLoading: boolean;
  error: string | null;
  /** True when the core ledger could not be read; the list then holds Test rows only. */
  ledgerUnavailable: boolean;

  // Meeting-specific deliveries
  meetingDeliveries: WebhookDeliveryAttempt[];
  isLoadingMeetingDeliveries: boolean;
  /** True when the core ledger could not be read, so the meeting's deliveries are not known. */
  meetingDeliveriesUnavailable: boolean;

  // Webhook config
  config: WebhookConfig | null;
  /** The secret a rotation just made, in the clear: the one time it can be read. */
  revealedSecret: string | null;
  isLoadingConfig: boolean;
  isSavingConfig: boolean;

  // Filters
  statusFilter: WebhookDeliveryStatus | "all";
  timeRange: "24h" | "7d" | "30d";

  // User context
  userId: number | null;
  setUserId: (id: number) => void;

  // Actions
  fetchDeliveries: () => Promise<void>;
  fetchMeetingDeliveries: (meetingId: string) => Promise<void>;
  fetchConfig: () => Promise<void>;
  saveConfig: (config: WebhookSettings) => Promise<void>;
  testWebhook: (url: string) => Promise<{ success: boolean; status?: number; time_ms?: number; error?: string }>;
  rotateSecret: () => Promise<string>;
  clearRevealedSecret: () => void;
  setStatusFilter: (filter: WebhookDeliveryStatus | "all") => void;
  setTimeRange: (range: "24h" | "7d" | "30d") => void;
}

function maskSecret(secret: string): string {
  if (!secret) return "";
  if (secret.length <= 8) return "••••••••";
  return secret.slice(0, 6) + "••••" + secret.slice(-4);
}

export const useWebhookStore = create<WebhookState>((set, get) => ({
  deliveries: [],
  stats: { total: 0, delivered: 0, retrying: 0, failed: 0 },
  isLoading: false,
  error: null,
  ledgerUnavailable: false,
  meetingDeliveries: [],
  isLoadingMeetingDeliveries: false,
  meetingDeliveriesUnavailable: false,
  config: null,
  revealedSecret: null,
  isLoadingConfig: false,
  isSavingConfig: false,
  userId: null,
  statusFilter: "all",
  timeRange: "7d",

  setUserId: (id: number) => set({ userId: id }),

  fetchDeliveries: async () => {
    set({ isLoading: true, error: null });
    try {
      const { statusFilter, timeRange, userId } = get();
      const params = new URLSearchParams();
      if (statusFilter !== "all") params.set("status", statusFilter);
      params.set("time_range", timeRange);
      if (userId) params.set("userId", String(userId));

      const response = await fetch(withBasePath(`/api/webhooks/deliveries?${params}`));
      if (!response.ok) {
        // If endpoint doesn't exist yet, use empty state
        if (response.status === 404) {
          set({ deliveries: [], stats: { total: 0, delivered: 0, retrying: 0, failed: 0 }, isLoading: false });
          return;
        }
        throw new Error("Failed to fetch webhook deliveries");
      }
      const data = await response.json();
      set({
        deliveries: data.deliveries || [],
        stats: data.stats || { total: 0, delivered: 0, retrying: 0, failed: 0 },
        ledgerUnavailable: data.ledger_unavailable === true,
        isLoading: false,
      });
    } catch (error) {
      set({ error: (error as Error).message, isLoading: false });
    }
  },

  fetchMeetingDeliveries: async (meetingId: string) => {
    set({ isLoadingMeetingDeliveries: true, meetingDeliveriesUnavailable: false });
    try {
      const response = await fetch(withBasePath(`/api/webhooks/deliveries/${meetingId}`));
      if (!response.ok) {
        if (response.status === 404) {
          set({ meetingDeliveries: [], isLoadingMeetingDeliveries: false });
          return;
        }
        throw new Error("Failed to fetch meeting webhook deliveries");
      }
      const data = await response.json();
      set({
        meetingDeliveries: data.attempts || [],
        meetingDeliveriesUnavailable: data.ledger_unavailable === true,
        isLoadingMeetingDeliveries: false,
      });
    } catch {
      // The dashboard's own route failed: the deliveries are not known, which is not the same as none.
      set({ meetingDeliveries: [], meetingDeliveriesUnavailable: true, isLoadingMeetingDeliveries: false });
    }
  },

  fetchConfig: async () => {
    const { userId } = get();
    set({ isLoadingConfig: true });
    try {
      const params = userId ? `?userId=${userId}` : "";
      const response = await fetch(withBasePath(`/api/webhooks/config${params}`));
      if (!response.ok) {
        if (response.status === 404) {
          set({ config: null, isLoadingConfig: false });
          return;
        }
        throw new Error("Failed to fetch webhook config");
      }
      const data = await response.json();
      set({ config: data, isLoadingConfig: false });
    } catch {
      set({ config: null, isLoadingConfig: false });
    }
  },

  saveConfig: async (configUpdate) => {
    const { userId } = get();
    set({ isSavingConfig: true });
    try {
      const response = await fetch(withBasePath("/api/webhooks/config"), {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...configUpdate, userId }),
      });
      if (!response.ok) throw new Error("Failed to save webhook config");
      const data = await response.json();
      // A typed secret replaces a rotated one, which then may no longer be shown.
      set({ config: data, isSavingConfig: false, ...(configUpdate.signing_secret ? { revealedSecret: null } : {}) });
    } catch (error) {
      set({ isSavingConfig: false });
      throw error;
    }
  },

  testWebhook: async (url: string) => {
    const { userId } = get();
    const response = await fetch(withBasePath("/api/webhooks/test"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, userId }),
    });
    return response.json();
  },

  rotateSecret: async () => {
    const { userId } = get();
    const response = await fetch(withBasePath("/api/webhooks/rotate-secret"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ userId }),
    });
    if (!response.ok) throw new Error("Failed to rotate secret");
    const data = await response.json();
    const { config } = get();
    set({
      revealedSecret: data.signing_secret,
      ...(config ? { config: { ...config, signing_secret_masked: maskSecret(data.signing_secret) } } : {}),
    });
    return data.signing_secret;
  },

  clearRevealedSecret: () => set({ revealedSecret: null }),

  setStatusFilter: (filter) => {
    set({ statusFilter: filter });
    get().fetchDeliveries();
  },

  setTimeRange: (range) => {
    set({ timeRange: range });
    get().fetchDeliveries();
  },
}));
