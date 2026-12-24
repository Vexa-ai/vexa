/**
 * In the page, Telemost: the tiles that show who is speaking.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export function startTelemostSignals({ botName }: { botName?: string }): void {
  const w = (globalThis as any) as Record<string, any>;
  // Telemost contributes the WHO signal the mixed audio can't carry: speaking tiles name
  // the pyannote clusters ('dom-active' hints).
  if (w.VexaBrowserUtils?.createTelemostSpeakers && !w.__vexaTelemostSpeakers) {
    w.__vexaTelemostSpeakers = w.VexaBrowserUtils.createTelemostSpeakers({
      selfName: botName,
      log: (m: string) => w.logBot?.('[TelemostSpeakers] ' + m),
      onSpeaking: (name: string, _id: string, isEnd: boolean, tMs: number) =>
        w.__vexaSpeakerHint?.(name, tMs, isEnd),
    });
  }
}
