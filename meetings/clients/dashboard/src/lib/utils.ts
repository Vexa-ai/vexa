// Two small helpers: joining class names, reading a time as UTC.
import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/**
 * Parse a timestamp string as UTC: the API returns timestamps without a timezone
 * suffix, which JavaScript would read as local time. One parser serves the
 * dashboard and the transcript library.
 */
export { parseUTCTimestamp } from "@vexaai/transcript-rendering"
