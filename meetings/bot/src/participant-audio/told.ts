/**
 * Whether sound may go out as far as the people in the meeting are concerned: they were told, and a line they write to
 * refuse is read. Nothing in a request switches this off.
 */
import type { SoundOff } from './messages.js';

const ASK_EVERY_MS = 1_000;
/** A page that does not answer in this time is not reading its chat. */
const ANSWER_WAIT_MS = 2_000;

export class Told {
  /** Why no sound goes out; null while it may. */
  off: SoundOff | null = 'notice_pending';
  private timer: NodeJS.Timeout | undefined;
  private ended = false;

  constructor(
    /** Whether the bot reads the chat right now. */
    private readonly isChatRead: () => Promise<boolean>,
    private readonly onChange: () => void,
    private readonly askEveryMs = ASK_EVERY_MS,
    private readonly answerWaitMs = ANSWER_WAIT_MS,
  ) {}

  /** The notice was seen in the meeting's chat, or it could not be posted, which is final. */
  notice(seen: boolean): void {
    if (this.ended || this.off !== 'notice_pending') return;
    if (seen) void this.watch(); else this.set('notice_not_posted');
  }

  end(): void {
    this.ended = true;
    clearTimeout(this.timer);
  }

  private async watch(): Promise<void> {
    const read = await this.ask();
    if (this.ended) return;
    this.set(read ? null : 'chat_unreadable');
    this.timer = setTimeout(() => void this.watch(), this.askEveryMs);
    this.timer.unref?.();
  }

  private async ask(): Promise<boolean> {
    let timer: NodeJS.Timeout | undefined;
    const late = new Promise<boolean>((resolve) => { timer = setTimeout(() => resolve(false), this.answerWaitMs); });
    try { return await Promise.race([this.isChatRead(), late]); } catch { return false; } finally { clearTimeout(timer); }
  }

  private set(off: SoundOff | null): void {
    if (off === this.off) return;
    this.off = off;
    this.onChange();
  }
}
