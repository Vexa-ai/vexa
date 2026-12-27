/**
 * In the page, Google Meet: the chat reader, then each participant's <audio> element as its own channel, each frame
 * named by who is lit at that moment, unless that person is speaking on another channel.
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
    // Each channel's current turn: who it is named after, whether that name is surely its own, and when it was last
    // loud enough for speech (a peak above LOUD, as in gmeet-capture's naming.ts). A turn ends a second after that, as
    // one does in the transcription lane without a frame (its ONSET_GAP).
    const TURN_GAP_MS = 1000, LOUD = 0.02;
    const turns = new Map<number, { name?: string; own: boolean; at: number }>();
    /** The light comes on after the voice and goes out after it. So the one lit name is not this channel's while it is
     *  another turn's own: the frame goes on without a name, and the turn is named once its own speaker is lit alone,
     *  or the other turn has ended.
     *
     *  A name is a turn's own when it is the turn's first while no other turn waits for one, or when nobody else
     *  sounds. A turn that changes its name while others sound may only be ending under the next speaker's light: it
     *  keeps that name from nobody. Sound too low for speech keeps no name either, nor changes its turn's. */
    const nameOf = (index: number, glow: string | undefined, loud: boolean, now: number): string | undefined => {
      for (const [channel, turn] of turns) if (now - turn.at > TURN_GAP_MS) turns.delete(channel);
      const turn = turns.get(index);
      const others = [...turns.values()].filter((other) => other !== turn);
      const name = others.some((other) => other.own && other.name === glow) ? undefined : glow;
      if (!loud) return !turn?.name || turn.name === name ? name : undefined;
      const own = !name ? !!turn?.own
        : turn?.name === name ? turn.own || !others.length
        : !turn?.name && others.every((other) => other.name);
      turns.set(index, { name: name ?? turn?.name, own, at: now });
      return name;
    };
    w.__vexaGmeetCapture = w.VexaBrowserUtils.createGmeetCapture({
      log: (m: string) => w.logBot?.('[PerSpeaker] ' + m),
      onAudio: (index: number, pcm: Float32Array) => {
        w.__vexaGmeetSpeakers?.reportTrackAudio?.(index);
        // Bind the glow name at capture time (the v1 producer's inversion): exactly-one-lit ⇒ name.
        const lit: string[] = w.__vexaGmeetSpeakers?.litNames?.() ?? [];
        const now = Date.now();
        const name = nameOf(index, lit.length === 1 ? lit[0] : undefined, pcm.some((v) => Math.abs(v) > LOUD), now);
        if (name) w.__vexaNamedAudioData(index, name, Array.from(pcm), now);
        else w.__vexaPerSpeakerAudioData(index, Array.from(pcm), now);
      },
    });
    await w.__vexaGmeetCapture.start();
    await w.__vexaRemoteAudioReady?.();
  }
}
