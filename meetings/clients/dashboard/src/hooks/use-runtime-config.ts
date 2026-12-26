// Reads the deployment's addresses when the page runs, since Next.js fixes public settings earlier.
"use client";

import { useState, useEffect } from "react";
import { withBasePath } from "@/lib/base-path";

interface RuntimeConfig {
  wsUrl: string;
  apiUrl: string;
  /** The API's public address for people to copy, or "" when the deployment declares none */
  publicApiUrl?: string;
  decisionListenerUrl: string;
  defaultBotName: string | null;
  authToken?: string | null;
  hostedMode?: boolean;
  webappUrl?: string;
  canTranscribe?: boolean;
  canRetranscribe?: boolean;
  botAccounts?: boolean;
  /** Recording a room with a phone (beta) is switched on by the operator. */
  roomRecording?: boolean;
  /** The voices of a room recording can be told apart here. */
  roomVoices?: boolean;
}

// Global cache to avoid refetching on every component mount
let cachedConfig: RuntimeConfig | null = null;
let configPromise: Promise<RuntimeConfig> | null = null;

async function fetchConfig(): Promise<RuntimeConfig> {
  const response = await fetch(withBasePath("/api/config"));
  if (!response.ok) {
    throw new Error("Failed to fetch runtime config");
  }
  return response.json();
}

/**
 * Hook to get runtime configuration (WebSocket URL, etc.)
 * This solves the Next.js limitation where NEXT_PUBLIC_* vars are only available at build time.
 */
export function useRuntimeConfig() {
  const [config, setConfig] = useState<RuntimeConfig | null>(() => cachedConfig);
  const [isLoading, setIsLoading] = useState(() => !cachedConfig);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (cachedConfig) {
      return;
    }

    if (!configPromise) {
      configPromise = fetchConfig();
    }

    configPromise
      .then((cfg) => {
        cachedConfig = cfg;
        setConfig(cfg);
        setIsLoading(false);
      })
      .catch((err) => {
        setError(err.message);
        setIsLoading(false);
        // Reset promise to allow retry
        configPromise = null;
      });
  }, []);

  return { config, isLoading, error };
}

/**
 * Get the decision listener URL synchronously (returns cached value or empty string)
 * For use in non-hook contexts or when you need immediate access
 */
export function getDecisionListenerUrl(): string {
  if (cachedConfig?.decisionListenerUrl) {
    return cachedConfig.decisionListenerUrl;
  }
  return "";
}

/**
 * Get the WebSocket URL synchronously (returns cached value or request-origin URL)
 * For use in non-hook contexts or when you need immediate access
 */
export function getWsUrl(): string {
  if (cachedConfig) {
    return cachedConfig.wsUrl;
  }
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}/ws`;
  }
  return "";
}

/**
 * Get the default bot name synchronously (returns cached value or product default)
 * For use in non-hook contexts or when you need immediate access
 */
export function getDefaultBotName(): string {
  if (cachedConfig?.defaultBotName) {
    return cachedConfig.defaultBotName;
  }
  // Fallback to default
  return "Vexa - Open Source Bot";
}

/**
 * Prefetch config - call this early in app initialization
 */
export async function prefetchConfig(): Promise<RuntimeConfig> {
  if (cachedConfig) {
    return cachedConfig;
  }
  if (!configPromise) {
    configPromise = fetchConfig();
  }
  cachedConfig = await configPromise;
  return cachedConfig;
}
