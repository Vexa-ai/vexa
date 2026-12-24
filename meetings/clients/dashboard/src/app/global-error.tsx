"use client";

import PageError from "./error";
import "./globals.css";

/** The layout itself broke, and the recording bar with it. */
export default function GlobalError({ reset }: { reset: () => void }) {
  return <html lang="en"><body><PageError reset={reset} /></body></html>;
}
