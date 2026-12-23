import type { Metadata, Viewport } from "next";
import "./globals.css";
import { headers } from "next/headers";
import { Analytics } from "./AnalyticsScript";
import { BRAND, brandCss } from "../platform/brand";
import { NONCE_HEADER, styleNonceBootstrap } from "./contentSecurityPolicy";
import { canvasOrigin } from "./canvasOrigin.mjs";
import { CANVAS_ORIGIN_META } from "../canvas/frame/protocol";
// Geist Sans and Geist Mono (SIL OFL 1.1, served unmodified as web fonts; logged as a Category B
// exception in license-exceptions.json). Each sets a CSS variable that tokens.css reads.
import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";

export const metadata: Metadata = {
  title: `${BRAND.name} Terminal`,
  description:
    "AI-first knowledge-worker terminal — Claude Code × Outlook on Vexa's meeting-bot + agentic-runtime backend.",
};

/** On a phone the soft keyboard RESIZES the page (rather than sliding over it), so the composer at the
 *  foot of a full-height shell stays above the keyboard while the reader types. */
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  interactiveWidget: "resizes-content",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // the response's script nonce (middleware.ts); reading it renders every page per request
  const nonce = (await headers()).get(NONCE_HEADER) ?? undefined;
  // where the Meeting Canvas frame is served from (canvas/runtime.tsx reads it); absent = this origin
  const canvas = canvasOrigin(process.env);
  return (
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <head>
        {canvas && <meta name={CANVAS_ORIGIN_META} content={canvas} />}
        {/* first: <style> elements scripts create carry this response's nonce (style-src-elem) */}
        {nonce && <script nonce={nonce} dangerouslySetInnerHTML={{ __html: styleNonceBootstrap(nonce) }} />}
        {/* apply the saved theme before first paint so day mode doesn't flash dark on reload */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: `try{if(localStorage.getItem('vexa.terminal.theme')==='light')document.documentElement.setAttribute('data-theme','light')}catch(e){}` }} />
        {brandCss() && <style nonce={nonce} dangerouslySetInnerHTML={{ __html: brandCss() }} />}
      </head>
      <body>
        {children}
        <Analytics nonce={nonce} />
      </body>
    </html>
  );
}
