/** The shapes of the answer: word, segment, result. Times are seconds from the start of the audio sent. */

export interface TranscriptionWord {
  word: string;
  start: number;
  end: number;
  probability: number;
}

export interface TranscriptionSegment {
  start: number;
  end: number;
  text: string;
  avg_logprob?: number;
  no_speech_prob?: number;
  compression_ratio?: number;
  words?: TranscriptionWord[];
}

export interface TranscriptionResult {
  text: string;
  /** What was spoken, as the service says; else the language asked for; else 'unknown'. */
  language: string;
  language_probability?: number;
  duration: number;
  segments: TranscriptionSegment[];
  /** The segments left out because the audio under them is near-silent, by their times (seconds from the start of
   *  the audio sent). Absent when none was. */
  overSilence?: { start: number; end: number }[];
}
