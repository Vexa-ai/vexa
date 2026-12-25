/**
 * In the page, Google Meet: the chat reader, then each participant's <audio> element as its own channel, each frame
 * named by who is lit at that moment.
 *
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

export async function startPerChannelCapture({ botName, watchPeople, tellLit }: { botName?: string; watchPeople?: boolean; tellLit?: boolean }): Promise<void> {
  const w = (globalThis as any) as Record<string, any>;
  // gmeet lane: the chat reader (opens the chat panel itself; the bot's own lines are skipped),
  // then per-channel capture + glow attribution (the SAME module the extension runs).
  if (w.VexaBrowserUtils?.createGmeetChat && !w.__vexaGmeetChat) {
    w.__vexaGmeetChat = w.VexaBrowserUtils.createGmeetChat({
      selfName: botName,
      log: (m: string) => w.logBot?.('[GmeetChat] ' + m),
      onFirstLook: (lines: number) => w.__vexaChatLooked?.(lines),
      onMessage: (m: { sender: string; text: string }) => w.__vexaChatMessage?.(m.sender, m.text),
    });
  }
  // Whether somebody joined, for whoever has to tell them (participant-audio).
  if (watchPeople && w.VexaBrowserUtils?.createGmeetPeople && !w.__vexaGmeetPeople) {
    w.__vexaGmeetPeople = w.VexaBrowserUtils.createGmeetPeople({
      log: (m: string) => w.logBot?.('[GmeetPeople] ' + m),
      onChange: (seen: { arrivals: number; readable: boolean }) => { void w.__vexaPeople?.(seen.arrivals, seen.readable); },
    });
  }
  if (w.VexaBrowserUtils?.createGmeetCapture && !w.__vexaGmeetCapture) {
    w.__vexaGmeetSpeakers = w.__vexaGmeetSpeakers
      ?? w.VexaBrowserUtils.createGmeetSpeakers?.({
        log: (m: string) => w.logBot?.('[PerSpeaker] ' + m),
        onParticipant: (name: string) => { void w.__vexaParticipantSeen?.(name); },
        onSpeaking: (name: string, isEnd: boolean) => { void w.__vexaParticipantSpeaking?.(name, isEnd); },
        onRosterScan: (scan: Record<string, unknown>) => { void w.__vexaRosterScan?.(scan); },
        onScan: tellLit ? (lit: string[], unnamed: number, tiles: string[]) => { void w.__vexaLit?.(lit, unnamed, tiles, Date.now()); } : undefined,
      });
    w.__vexaGmeetCapture = w.VexaBrowserUtils.createGmeetCapture({
      log: (m: string) => w.logBot?.('[PerSpeaker] ' + m),
      onAudio: (index: number, pcm: Float32Array) => {
        w.__vexaGmeetSpeakers?.reportTrackAudio?.(index);
        // Bind the glow name at capture time (the v1 producer's inversion): exactly-one-lit ⇒ name.
        const lit: string[] = w.__vexaGmeetSpeakers?.litNames?.() ?? [];
        const glow = lit.length === 1 ? lit[0] : undefined;
        if (glow) w.__vexaNamedAudioData(index, glow, Array.from(pcm), Date.now());
        else w.__vexaPerSpeakerAudioData(index, Array.from(pcm), Date.now());
      },
    });
    await w.__vexaGmeetCapture.start();
    await w.__vexaRemoteAudioReady?.();
  }
}
