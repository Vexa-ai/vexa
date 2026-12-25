/**
 * In the page, Teams: open the chat panel and read the chat.
 *
 * The reader hands over only lines written after the bot was let in, and none of the bot's own.
 * Runs in the browser: no imports, no closure. See README.md in this folder.
 */

/** Resolves `true` once the chat can be read and every line on screen that counts has reached the bot, `false` when it
 *  cannot be. A chat in which nobody wrote may show a field to write in and no list: then `__vexaChatNoList` is asked for
 *  a line of the bot's own, which may bring the list. When a chat that could be read no longer can, the page calls
 *  `__vexaChatLost`. */
export function startTeamsChat({ selfName, admittedAt }: { selfName?: string; admittedAt?: number }): Promise<boolean> {
  const w = (globalThis as any) as Record<string, any>;
  const heard = typeof w.__vexaChatMessage === 'function' && typeof w.__vexaChatLost === 'function';
  if (!heard || !w.VexaBrowserUtils?.createTeamsChat || w.__vexaTeamsChat) return Promise.resolve(false);
  return new Promise((resolve, reject) => {
    let crossing: Promise<unknown>[] | null = [];
    const settle = (readable: boolean): void => {
      if (!crossing) return;
      const lines = crossing;
      crossing = null;
      Promise.all(lines).then(() => resolve(readable), reject);
    };
    // The list of a line that went out is found within a few looks of the reader, one a second.
    const afterOwnLine = (posted: unknown): void => { if (posted === true) setTimeout(() => settle(false), 10_000); else settle(false); };
    try {
      w.__vexaTeamsChat = w.VexaBrowserUtils.createTeamsChat({
        openPanel: true,
        selfName,
        admittedAt,
        log: (m: string) => w.logBot?.('[TeamsChat] ' + m),
        onFirstLook: (lines: number) => w.__vexaChatLooked?.(lines),
        onMessage: (m: { sender: string; text: string }) => {
          const sent = w.__vexaChatMessage(m.sender, m.text);
          crossing?.push(sent);
        },
        onReadable: (readable: boolean, barrier: string | null) => {
          if (!crossing) { if (!readable) w.__vexaChatLost(); return; }
          if (readable || barrier !== 'no_list' || !w.__vexaChatNoList) { settle(readable); return; }
          Promise.resolve(w.__vexaChatNoList()).then(afterOwnLine, () => settle(false));
        },
      });
    } catch (e) { reject(e); }
  });
}
