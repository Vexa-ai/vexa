- **A meeting that ends with its own reason keeps it when transcription or the recording also degraded.** A
  failure's error text or a chat stop's word is the meeting's stored reason. The speech-to-text summary
  (`stt_degraded: …`) or the recording's (`recording_failed: …`) fills the reason only when the end gives
  none; their details (`stt_fault`, `recording_fault`) are sent either way.
