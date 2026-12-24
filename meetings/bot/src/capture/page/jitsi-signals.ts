/**
 * In the page, Jitsi: the dominant speaker, and the chat.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export function startJitsiSignals({ botName }: { botName?: string }): void {
  const w = (globalThis as any) as Record<string, any>;
  // Jitsi contributes the WHO + chat signals the mixed audio can't carry:
  // dominant-speaker changes name the pyannote clusters ('dom-active' hints),
  // and chat messages cross to the Node side as transcript `chat` segments.
  if (w.VexaBrowserUtils?.createJitsiSpeakers && !w.__vexaJitsiSpeakers) {
    w.__vexaJitsiSpeakers = w.VexaBrowserUtils.createJitsiSpeakers({
      selfName: botName,
      log: (m: string) => w.logBot?.('[JitsiSpeakers] ' + m),
      onSpeaking: (name: string, _id: string, isEnd: boolean, tMs: number) =>
        w.__vexaSpeakerHint?.(name, tMs, isEnd),
    });
  }
  if (w.VexaBrowserUtils?.createJitsiChat && !w.__vexaJitsiChat) {
    w.__vexaJitsiChat = w.VexaBrowserUtils.createJitsiChat({
      log: (m: string) => w.logBot?.('[JitsiChat] ' + m),
      onFirstLook: (lines: number) => w.__vexaChatLooked?.(lines),
      // A line from before the reader came that has a time goes along for a stop word in it, and is not kept.
      onMessage: (m: { sender: string; text: string; at?: number; standing?: true }) =>
        w.__vexaChatMessage?.(m.sender, m.text, { at: m.at, standing: m.standing === true, unkept: m.standing === true && m.at !== undefined }),
    });
  }
}
