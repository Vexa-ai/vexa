/**
 * What one aloneness rule may answer, and the two basic rules: nobody has been heard for a whole window, and no
 * remote source has started to sound in it.
 */
import type { RemoteAudioActivitySnapshot } from './activity-tap.js';

/** `capture-fault` = "these streams are connected and we are hearing NOTHING from them" — the bot is
 *  deaf, not alone. It is not an immediate leave verdict and not a veto of one: it holds `left_alone`
 *  for one repair attempt and one further window, says so loudly, and then leaves with the fault
 *  recorded (#1192). */
export type AlonenessVerdict = 'alone' | 'not-alone' | 'unavailable' | 'capture-fault';

/** One deployment-selectable rule. Future presence checks can veto by returning not-alone. */
export interface AlonenessAdapter {
  readonly name: string;
  evaluate(snapshot: RemoteAudioActivitySnapshot, now: number, windowMs: number): AlonenessVerdict;
}

export const silenceAlonenessAdapter: AlonenessAdapter = {
  name: 'silence',
  evaluate(snapshot, now, windowMs): AlonenessVerdict {
    if (!snapshot.available || snapshot.lastRemoteAudioAt === undefined) return 'unavailable';
    return now - snapshot.lastRemoteAudioAt >= windowMs ? 'alone' : 'not-alone';
  },
};

/** Somebody the transport heard within the window is in the room, whatever the captured PCM read. */
export const speakingSourceAdapter: AlonenessAdapter = {
  name: 'speaking-source',
  evaluate(snapshot, now, windowMs): AlonenessVerdict {
    return snapshot.lastRemoteSourceAt !== undefined && now - snapshot.lastRemoteSourceAt < windowMs ? 'not-alone' : 'alone';
  },
};
