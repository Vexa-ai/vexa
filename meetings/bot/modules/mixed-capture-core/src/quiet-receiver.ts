import { observedPeerConnections } from './remote-audio-hook.js';

// A Web Audio processor can supply zeros even after its source stalls. Only credit
// a filtered frame when the single remote receiver itself advanced in silence.
export function quietReceiverProbe(streams: MediaStream[], notify: () => void, now = () => performance.now()) {
  let prev: { receiver: RTCRtpReceiver; ssrc: number; packets: number; seconds: number; energy: number; at: number } | undefined;
  let next = 0, pending = false, stopped = false;
  function receiver() {
    const tracks = new Set(streams.flatMap(s => s.getAudioTracks()).filter(t => t.readyState === 'live' && !t.muted && t.enabled));
    if (tracks.size !== 1) return;
    const matches = observedPeerConnections().flatMap(pc => (pc.getReceivers?.() ?? []) as RTCRtpReceiver[])
      .filter(r => tracks.has(r.track));
    return matches.length === 1 ? matches[0] : undefined;
  }
  async function sample() {
    const at = now();
    if (stopped || pending || at < next) return;
    pending = true;
    next = at + 2000;
    const last = prev;
    prev = undefined;
    try {
      const r = receiver();
      if (!r) return;
      const stats = await r.getStats();
      if (stopped || now() - at > 2000 || r !== receiver()) return;
      const rows: RTCInboundRtpStreamStats[] = [];
      stats.forEach(row => {
        if (row.type === 'inbound-rtp' && row.kind === 'audio') rows.push(row);
      });
      if (rows.length !== 1) return;
      const { ssrc, packetsReceived: packets, totalSamplesDuration: seconds, totalAudioEnergy: energy } = rows[0]!;
      if (packets == null || seconds == null || energy == null ||
          ![ssrc, packets, seconds, energy].every(v => Number.isFinite(v) && v >= 0)) return;
      prev = { receiver: r, ssrc, packets, seconds, energy, at };
      if (last && last.receiver === r && last.ssrc === ssrc && at - last.at < 5000 &&
          packets > last.packets && seconds > last.seconds && energy === last.energy) notify();
    } catch { /* Missing statistics leave the capture guard unchanged. */ }
    finally { pending = false; }
  }
  return { sample, stop: () => { stopped = true; prev = undefined; } };
}
